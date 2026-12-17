/**
 * The video annotation workspace, in a real browser.
 *
 * `main_video.ts` is a page nothing else exercises: the image session never
 * loads it, so a regression there is invisible to the rest of the suite.
 * Expects `tests/e2e/serve.py` running with a `VideoDemo` project of three
 * clips and forty labels. In the first clip a red square steps 5 px right per
 * frame: x = 40 + 5n, y 60..160, so the frame on screen can be read off the
 * canvas and checked against the frame the editor thinks it is on; a blue
 * disc of radius 26 stands still at (275, 200).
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
// A video has no frame to draw while a seek decodes (readyState below
// HAVE_CURRENT_DATA): Firefox and hardware decoders draw nothing then, where
// headless Chromium keeps the old picture. Draw like them, so the suite sees
// what their users see.
await page.addInitScript(() => {
    const draw = CanvasRenderingContext2D.prototype.drawImage;
    CanvasRenderingContext2D.prototype.drawImage = function (source, ...rest) {
        if (source instanceof HTMLVideoElement && source.seeking) return;
        return draw.call(this, source, ...rest);
    };
});
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });
page.on('pageerror', (e) => pageErrors.push(`${e.message}`));

await page.goto(`${BASE}/auth/login`);
await page.fill('input[name="identifier"]', 'pwuser');
await page.fill('input[name="password"]', 'pw-secret');
await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
step('video workspace renders', await page.locator('#video-canvas').count() === 1);
step('the video list is populated', (await page.locator('.video-item').count()) > 0);
const blocked = await page.evaluate((selectors) => selectors.map((selector) => {
    const element = document.querySelector(selector);
    if (!element) return `${selector}: missing`;
    // dispatchEvent returns false once a listener called preventDefault.
    const shown = element.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
    return shown ? `${selector}: menu` : `${selector}: blocked`;
}), ['#video-canvas', '.vv-stage']);
step('right-click shows no menu over the video', blocked.every((r) => r.endsWith('blocked')), blocked.join(', '));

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
await page.waitForFunction(() => document.querySelector('#frame-total')?.textContent !== '0'
    && document.querySelector('#loading-overlay')?.hidden, null, { timeout: 20000 });

const frameCount = await page.evaluate(() => document.querySelectorAll('.video-item').length);
step('frames loaded through the API', frameCount > 0, `videos=${frameCount}`);

/** Where the red square's left edge is on the canvas, in video pixels, and the editor's frame. */
async function shownFrame() {
    return page.evaluate(async () => {
        const { globals } = await import('/static/js/video_globals.js');
        const c = globals.canvas;
        const { x, y, zoom } = globals.viewport;
        const row = Math.round(y + 110 * zoom);
        const pixels = c.getContext('2d').getImageData(0, row, c.width, 1).data;
        let left = -1;
        for (let i = 0; i < c.width; i++) {
            const [r, g, b] = pixels.slice(i * 4, i * 4 + 3);
            if (r > 150 && g < 100 && b < 100) { left = i; break; }
        }
        return { index: globals.currentFrameIndex, edge: (left - x) / zoom };
    });
}
const inSync = ({ index, edge }) => Math.abs(edge - (40 + 5 * index)) <= 2.5;

// Frame stepping: the picture and the frame index move together, both ways.
const steps = [];
for (const key of ['ArrowRight', 'ArrowRight', 'ArrowRight', 'ArrowLeft']) {
    await page.keyboard.press(key);
    await page.waitForTimeout(250);
    steps.push(await shownFrame());
}
step('arrow keys step one frame and show it', steps.map(s => s.index).join() === '1,2,3,2' && steps.every(inSync),
    JSON.stringify(steps));

// Seeking keeps the last frame on screen until the next one has decoded: sampled
// on every animation frame while stepping, jumping and dragging across the
// timeline, the picture is never blank or a single colour.
await page.evaluate(async () => {
    const { globals } = await import('/static/js/video_globals.js');
    const c = globals.canvas;
    const g = c.getContext('2d', { willReadFrequently: true });
    const probe = { samples: 0, blank: 0, running: true };
    window.__probe = probe;
    const sample = () => {
        if (!probe.running) return;
        const { x, y, zoom } = globals.viewport;
        const w = Math.round(globals.currentVideo.videoWidth * zoom);
        const h = Math.round(globals.currentVideo.videoHeight * zoom);
        const d = g.getImageData(Math.round(x), Math.round(y), w, h).data;
        let lo = Infinity;
        let hi = -Infinity;
        for (let i = 0; i < d.length; i += 4 * 53) {
            const v = d[i] + d[i + 1] + d[i + 2] + d[i + 3];
            lo = Math.min(lo, v);
            hi = Math.max(hi, v);
        }
        probe.samples += 1;
        if (hi - lo < 40) probe.blank += 1;
        requestAnimationFrame(sample);
    };
    requestAnimationFrame(sample);
});
for (const key of ['ArrowRight', 'ArrowRight', 'ArrowRight', 'End', 'ArrowLeft', 'ArrowLeft', 'Home', 'ArrowRight']) {
    await page.keyboard.press(key);
}
await page.waitForTimeout(400);
{
    const tlBox = await page.locator('#timeline-canvas').boundingBox();
    await page.mouse.move(tlBox.x + 110, tlBox.y + 60);
    await page.mouse.down();
    await page.mouse.move(tlBox.x + tlBox.width - 4, tlBox.y + 60, { steps: 30 });
    await page.mouse.move(tlBox.x + 110, tlBox.y + 60, { steps: 30 });
    await page.mouse.up();
}
await page.waitForTimeout(400);
const probe = await page.evaluate(() => { window.__probe.running = false; return window.__probe; });
step('seeking never paints a blank frame', probe.samples > 20 && probe.blank === 0,
    `${probe.blank} blank of ${probe.samples} samples`);
const settled = await shownFrame();
step('a drag across the timeline settles on the frame under the pointer', settled.index === 0 && inSync(settled),
    JSON.stringify(settled));

// Playback: sampled mid-play and after pausing, the boxes' frame is the picture's frame.
await page.keyboard.press('Home');
await page.keyboard.press('Space');
await page.waitForTimeout(700);
const playing = await shownFrame();
await page.keyboard.press('Space');
await page.waitForTimeout(300);
const paused = await shownFrame();
step('while playing, the frame shown is the frame edited', playing.index > 2 && inSync(playing), JSON.stringify(playing));
step('pausing stops on a whole frame, in sync', inSync(paused), JSON.stringify(paused));

// The timeline: a click seeks there, Shift-drag selects a range.
const tl = await page.locator('#timeline-canvas').boundingBox();
const tlX = (index) => page.evaluate(async (i) => {
    const { globals } = await import('/static/js/video_globals.js');
    const w = globals.tlCanvas.clientWidth;
    return 104 + (i + 0.5) * (w - 104) / globals.frames.length;
}, index);
await page.mouse.click(tl.x + await tlX(14), tl.y + 60);
await page.waitForTimeout(300);
const clicked = await shownFrame();
step('clicking the timeline seeks to that frame', clicked.index === 14 && inSync(clicked), JSON.stringify(clicked));
await page.keyboard.down('Shift');
await page.mouse.move(tl.x + await tlX(4), tl.y + 60);
await page.mouse.down();
await page.mouse.move(tl.x + await tlX(9), tl.y + 60, { steps: 5 });
await page.mouse.up();
await page.keyboard.up('Shift');
step('Shift-drag on the timeline selects a range',
    (await page.locator('#range-label').innerText()) === 'Frames 4\u20139', await page.locator('#range-label').innerText());
await page.keyboard.press('Escape');
await page.keyboard.press('Home');

// Draw a box: picks a class, enters rect mode, drags on the canvas.
await page.locator('.classes-bottom .class-tag-label').first().click();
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

// Keyframes on frames 2 and 12, on the square; then navigate between them.
/** Drag a box over [x0, y0, x1, y1], in video pixels, on frame `frame`. */
async function drawBox(frame, box) {
    await page.fill('#frame-input', String(frame));
    await page.press('#frame-input', 'Enter');
    await page.waitForTimeout(250);
    const [x0, y0, x1, y1] = await page.evaluate(async ([bx0, by0, bx1, by1]) => {
        const { globals } = await import('/static/js/video_globals.js');
        const r = globals.canvas.getBoundingClientRect();
        const v = globals.viewport;
        return [r.left + v.x + bx0 * v.zoom, r.top + v.y + by0 * v.zoom,
                r.left + v.x + bx1 * v.zoom, r.top + v.y + by1 * v.zoom];
    }, box);
    await page.mouse.move(x0, y0);
    await page.mouse.down();
    await page.mouse.move(x1, y1, { steps: 6 });
    await page.mouse.up();
}
const drawOnSquare = (frame) => drawBox(frame, [40 + 5 * frame, 60, 140 + 5 * frame, 160]);
await page.locator('.classes-bottom .class-tag-label').first().click();
await page.click('#rect-mode');
await drawOnSquare(2);
await drawOnSquare(12);
await page.keyboard.press('Home');
const hops = [];
for (const key of ['Shift+ArrowRight', 'Shift+ArrowRight', 'Shift+ArrowLeft']) {
    await page.keyboard.press(key);
    await page.waitForTimeout(200);
    hops.push((await shownFrame()).index);
}
step('Shift+arrows jump between keyframes', hops.join() === '2,12,2', hops.join());

// The right button does nothing: not on a box on the canvas, not on the timeline.
const rightOnBox = await page.evaluate(async () => {
    const { globals } = await import('/static/js/video_globals.js');
    const r = globals.canvas.getBoundingClientRect();
    const a = globals.annotations.find((x) => x.type === 'rect');
    const v = globals.viewport;
    return { x: a.x, y: a.y, sx: r.left + v.x + (a.x + a.width / 2) * v.zoom, sy: r.top + v.y + (a.y + a.height / 2) * v.zoom };
});
await page.mouse.move(rightOnBox.sx, rightOnBox.sy);
await page.mouse.down({ button: 'right' });
await page.mouse.move(rightOnBox.sx + 50, rightOnBox.sy + 30, { steps: 6 });
await page.mouse.up({ button: 'right' });
const boxAfterRight = await page.evaluate(async () => {
    const { globals } = await import('/static/js/video_globals.js');
    const a = globals.annotations.find((x) => x.type === 'rect');
    return { x: a.x, y: a.y };
});
step('a right-drag on the video canvas moves nothing',
    boxAfterRight.x === rightOnBox.x && boxAfterRight.y === rightOnBox.y, JSON.stringify(boxAfterRight));
const rangeBefore = await page.locator('#range-label').innerText();
await page.mouse.move(tl.x + await tlX(3), tl.y + 60);
await page.mouse.down({ button: 'right' });
await page.mouse.move(tl.x + await tlX(8), tl.y + 60, { steps: 5 });
await page.mouse.up({ button: 'right' });
step('a right-drag on the timeline selects nothing',
    (await page.locator('#range-label').innerText()) === rangeBefore, await page.locator('#range-label').innerText());

// Track: the range by I and O, then interpolation and an OpenCV tracker.
await page.keyboard.press('i');
await page.fill('#frame-input', '12');
await page.press('#frame-input', 'Enter');
await page.keyboard.press('o');
/** Start the tracker and wait for its job's card in the activity tray to end; null, or why it failed. */
async function runTracker(timeout) {
    const started = page.waitForResponse((r) => /\/videos\/\d+\/tracking$/.test(r.url()) && r.request().method() === 'POST');
    await page.click('#start-tracking');
    const job = await (await started).json();
    const note = page.locator(`.vf-tray .vf-note[data-job="${job.id}"]:not([data-running])`);
    await note.waitFor({ timeout });
    return (await note.evaluate((el) => el.classList.contains('vf-note--error')))
        ? note.locator('.vf-note__body').textContent() : null;
}
async function track(method, last) {
    await page.keyboard.press('t');
    await page.locator('#tracker-modal.is-open').waitFor();
    await page.click(`.method-option[data-method="${method}"]`);
    const failure = await runTracker(120000);
    if (failure) throw new Error(`tracking failed: ${failure}`);
    return page.evaluate(async (end) => {
        const { globals } = await import('/static/js/video_globals.js');
        const boxes = {};
        for (let n = 3; n <= end; n++) {
            const p = globals.annotationMap[n].find(a => a.isPreannotation);
            boxes[n] = p ? [Math.round(p.x), Math.round(p.y), Math.round(p.width), Math.round(p.height), p.origin] : null;
        }
        return boxes;
    }, last);
}
const interpolated = await track('interpolate', 11);
step('interpolation fills every frame between the keyframes',
    Object.values(interpolated).every(b => b && b[4] === 'tracker:interpolate')
    && Math.abs(interpolated[7][0] - 75) <= 2, JSON.stringify(interpolated[7]));
const timelineRow = await page.evaluate(async () => {
    const { globals } = await import('/static/js/video_globals.js');
    return globals.annotationMap.filter(f => f.some(a => a.isPreannotation)).length;
});
step('tracked frames are on the timeline', timelineRow === 9, `frames=${timelineRow}`);

await page.keyboard.press('Escape');
await page.fill('#frame-input', '2');
await page.press('#frame-input', 'Enter');
await page.keyboard.press('i');
await page.keyboard.press('End');
await page.keyboard.press('o');
const tracked = await track('cv2', 19);
/** IoU of a tracked [x, y, w, h] with the square on frame n. */
function iouWithSquare([x, y, w, h], n) {
    const left = 40 + 5 * n;
    const ix = Math.max(0, Math.min(x + w, left + 100) - Math.max(x, left));
    const iy = Math.max(0, Math.min(y + h, 160) - Math.max(y, 60));
    return (ix * iy) / (w * h + 100 * 100 - ix * iy);
}
// The flat red square gives CSRT little texture, so it wobbles a few pixels: judge by overlap.
const ious = Object.entries(tracked).filter(([n]) => n !== '12')
    .map(([n, b]) => (b ? iouWithSquare(b, Number(n)) : 0));
step('the OpenCV tracker follows the square', Math.min(...ious) > 0.5,
    `min IoU ${Math.min(...ious).toFixed(2)}, mean ${(ious.reduce((a, b) => a + b) / ious.length).toFixed(2)}`);
await page.fill('#frame-input', '17');
await page.press('#frame-input', 'Enter');
await page.waitForTimeout(300);
const onFrame = await page.evaluate(async () => {
    const { globals } = await import('/static/js/video_globals.js');
    return globals.annotations.map(a => [a.isPreannotation, a.origin]);
});
step('the tracked box is on the frame after tracking', onFrame.length === 1 && onFrame[0][1] === 'tracker:csrt',
    JSON.stringify(onFrame));

// SAM 2.1 twice over frames 2-19: once from the square's keyframes, then again
// after a box on the disc joins the square's on frame 12. Two boxes on one
// frame used to fail with "maskmem_features ... cannot be empty".
const methods = await page.evaluate(async () => (await (await import('/static/js/api.js')).api.videos.trackingOptions()).methods);
if (methods.includes('sam2')) {
    async function trackWithSam() {
        await page.keyboard.press('t');
        await page.locator('#tracker-modal.is-open').waitFor();
        await page.click('.method-option[data-method="sam2"]');
        await page.selectOption('#sam-device', 'cpu');
        const failure = await runTracker(300000);
        const tracks = await page.evaluate(async () => {
            const { globals } = await import('/static/js/video_globals.js');
            return globals.annotationMap.map(frame => frame.filter(a => a.isPreannotation)
                .map(a => [a.label, a.x, a.y, a.width, a.height, a.origin]));
        });
        return { failure, tracks };
    }
    const iou = ([x, y, w, h], [tx, ty, tw, th]) => {
        const ix = Math.max(0, Math.min(x + w, tx + tw) - Math.max(x, tx));
        const iy = Math.max(0, Math.min(y + h, ty + th) - Math.max(y, ty));
        return (ix * iy) / (w * h + tw * th - ix * iy);
    };
    const meanIou = (tracks, label, frames, truth) => frames.reduce((sum, n) => {
        const a = tracks[n].find(t => t[0] === label);
        return sum + (a ? iou(a.slice(1, 5), truth(n)) : 0);
    }, 0) / frames.length;
    const square = n => [40 + 5 * n, 60, 100, 100];
    const disc = () => [249, 174, 52, 52];
    const span = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => a + i).filter(n => n !== 12);

    const first = await trackWithSam();
    step('SAM 2.1 tracks from the keyframes', !first.failure && meanIou(first.tracks, 'box', span(3, 19), square) > 0.7,
        first.failure ?? `square IoU ${meanIou(first.tracks, 'box', span(3, 19), square).toFixed(2)}`);
    await page.locator('.classes-bottom .class-tag[data-class="blob"] .class-tag-label').click();
    await drawBox(12, [249, 174, 301, 226]);
    const second = await trackWithSam();
    step('SAM 2.1 tracks again after a box is added on a later frame', !second.failure
        && meanIou(second.tracks, 'box', span(3, 19), square) > 0.7 && meanIou(second.tracks, 'blob', span(13, 19), disc) > 0.7
        && second.tracks.every(frame => frame.every(a => a[5] === 'tracker:sam2')),
        second.failure ?? `square IoU ${meanIou(second.tracks, 'box', span(3, 19), square).toFixed(2)}, `
            + `disc IoU ${meanIou(second.tracks, 'blob', span(13, 19), disc).toFixed(2)}`);
} else {
    console.log('  SKIP  SAM 2.1 re-tracking: this server cannot run sam2');
}

// The sidebar: videos on top, labels at the bottom, each list scrolling on
// its own in a short window, and a search over the labels.
await page.setViewportSize({ width: 1280, height: 480 });
const sidebar = await page.evaluate(() => {
    const list = (selector) => {
        const el = document.querySelector(selector);
        const scrolls = el.scrollHeight > el.clientHeight + 4;
        el.scrollTop = 40;
        const moved = el.scrollTop > 0;
        el.scrollTop = 0;
        return { scrolls, moved, top: el.getBoundingClientRect().top, bottom: el.getBoundingClientRect().bottom };
    };
    const aside = document.querySelector('.vv-sidebar').getBoundingClientRect();
    return { videos: list('.videos-list'), labels: list('.classes-bottom'), bottom: aside.bottom };
});
step('the videos list sits above the labels', sidebar.videos.bottom <= sidebar.labels.top
    && sidebar.bottom - sidebar.labels.bottom < 20, JSON.stringify(sidebar));
step('both lists scroll on their own', sidebar.videos.scrolls && sidebar.videos.moved
    && sidebar.labels.scrolls && sidebar.labels.moved, JSON.stringify(sidebar));
await page.setViewportSize({ width: 1280, height: 720 });
await page.fill('#class-search-input', 'part 1');
const matching = await page.$$eval('.classes-bottom .class-tag:not([hidden])', els => els.map(e => e.dataset.class));
step('the label search filters the labels', matching.length === 10 && matching.every(l => l.startsWith('part 1')),
    matching.join(','));
await page.press('#class-search-input', 'Enter');
const picked = await page.$eval('.classes-bottom .class-tag.selected', el => el.dataset.class);
step('Enter in the search picks the first match', picked === 'part 10', picked);
await page.focus('#class-search-input');
await page.keyboard.press('Escape');
const shownAgain = await page.locator('.classes-bottom .class-tag:not([hidden])').count();
await page.keyboard.press('2');
const byKey = await page.$eval('.classes-bottom .class-tag.selected', el => el.dataset.class);
step('Escape clears the search, and number keys still pick labels', shownAgain === 40 && byKey === 'blob',
    `${shownAgain} shown, picked ${byKey}`);

console.log(`\n--- console errors ---\n  ${consoleErrors.length ? consoleErrors.join('\n  ') : 'none'}`);
console.log(`--- uncaught page errors ---\n  ${pageErrors.length ? pageErrors.join('\n  ') : 'none'}`);
console.log(`\nRESULT: ${passed}/${passed + failed} steps passed, ${consoleErrors.length} console errors, ${pageErrors.length} page errors`);
await browser.close();
process.exit(failed || pageErrors.length || consoleErrors.length ? 1 : 0);
