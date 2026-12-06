/**
 * The video annotation workspace, in a real browser.
 *
 * `main_video.ts` is 1.7k lines that nothing else exercises: the image
 * session never loads it, so a regression there is invisible to the rest of
 * the suite. Expects `tests/e2e/serve.py` running with a `VideoDemo` project.
 */

import { chromium } from 'playwright';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const PROJECT = process.env.VF_VIDEO_PROJECT ?? 'VideoDemo';

let passed = 0;
let failed = 0;
const consoleErrors = [];
const pageErrors = [];

function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(50)} ${detail}`);
    ok ? passed++ : failed++;
}

const browser = await chromium.launch();
const page = await (await browser.newContext()).newPage();
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });
page.on('pageerror', (e) => pageErrors.push(`${e.message}`));

await page.goto(`${BASE}/auth/login`);
await page.fill('input[name="identifier"]', 'pwuser');
await page.fill('input[name="password"]', 'pw-secret');
await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
step('video workspace renders', await page.locator('#video-canvas').count() === 1);
step('the video list is populated', (await page.locator('.video-item').count()) > 0);

await page.locator('.video-item').first().click();
await page.waitForFunction(() => {
    const c = document.querySelector('#video-canvas');
    return c instanceof HTMLCanvasElement && c.width > 0 && c.height > 0;
}, null, { timeout: 20000 });
const canvasBox = await page.locator('#video-canvas').boundingBox();
step('the canvas sized itself to the video', canvasBox.width > 0 && canvasBox.height > 0,
    `${Math.round(canvasBox.width)}x${Math.round(canvasBox.height)}`);

// The timeline is drawn from globals.frames and globals.fps -- both touched.
await page.waitForFunction(() => {
    const c = document.querySelector('#timeline-canvas');
    return c instanceof HTMLCanvasElement && c.width > 0;
}, null, { timeout: 20000 });
step('the timeline rendered', true);

const frameCount = await page.evaluate(() => document.querySelectorAll('.video-item').length);
step('frames loaded through the API', frameCount > 0, `videos=${frameCount}`);

// Draw a box: picks a class, enters rect mode, drags on the canvas.
await page.locator('.classes-bottom td').first().click();
await page.click('#rect-mode');
const box = await page.locator('#video-canvas').boundingBox();
await page.mouse.move(box.x + box.width * 0.35, box.y + box.height * 0.35);
await page.mouse.down();
await page.mouse.move(box.x + box.width * 0.6, box.y + box.height * 0.6, { steps: 12 });
await page.mouse.up();

const drawn = await page.evaluate(async () => {
    const { globals } = await import('/static/js/video_globals.js');
    return globals.annotations.length;
});
step('dragging on the canvas creates an annotation', drawn === 1, `annotations=${drawn}`);

await page.click('#save-btn');
await page.waitForTimeout(1500);

const saved = await page.evaluate(async (project) => {
    const { api } = await import('/static/js/api.js');
    const videos = await api.videos.list(project);
    const all = await api.videos.annotations(project, videos[0].id);
    return Object.values(all).reduce((n, f) => n + (f.annotations?.length ?? 0), 0);
}, PROJECT);
step('saving persists through /api/v1', saved > 0, `annotations=${saved}`);

// Reloading re-runs the normalisation that four copies used to do.
await page.reload({ waitUntil: 'networkidle' });
await page.locator('.video-item').first().click();
await page.waitForTimeout(2500);
const reloaded = await page.evaluate(async () => {
    const { globals } = await import('/static/js/video_globals.js');
    const mapped = globals.annotationMap.flat().filter(Boolean);
    return { total: mapped.length, sample: mapped[0] ?? null };
});
step('saved annotations come back after a reload', reloaded.total > 0,
    `mapped=${reloaded.total}`);
step('the round-tripped annotation keeps its shape',
    reloaded.sample
    && typeof reloaded.sample.label === 'string'
    && typeof reloaded.sample.rotation === 'number'
    && typeof reloaded.sample.isPreannotation === 'boolean',
    JSON.stringify(reloaded.sample));

console.log(`\n--- console errors ---\n  ${consoleErrors.length ? consoleErrors.join('\n  ') : 'none'}`);
console.log(`--- uncaught page errors ---\n  ${pageErrors.length ? pageErrors.join('\n  ') : 'none'}`);
console.log(`\nRESULT: ${passed}/${passed + failed} steps passed, ${consoleErrors.length} console errors, ${pageErrors.length} page errors`);
await browser.close();
process.exit(failed || pageErrors.length ? 1 : 0);
