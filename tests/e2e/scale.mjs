/**
 * The image browser on a very large project: start the seeded server with
 * E2E_LARGE=200000 (tests/e2e/serve.py) and point VF_BASE at it.
 *
 * Measures what an annotator feels -- page load, first thumbnails, scroll
 * smoothness, memory -- and the API latency per page, then checks budgets.
 */

import { launch, settled } from './waits.mjs';
const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const PROJECT = process.env.VF_PROJECT ?? 'Large';
const GRID = '#image-grid';
const THUMB = '#image-grid .vb-thumb';

const browser = await launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
const cdp = await context.newCDPSession(page);
await cdp.send('Performance.enable');
const metrics = async () => {
  const { metrics: m } = await cdp.send('Performance.getMetrics');
  const get = (name) => m.find((x) => x.name === name)?.value ?? 0;
  return { heapMB: +(get('JSHeapUsedSize') / 2 ** 20).toFixed(1), nodes: get('Nodes') };
};

// Long tasks and frame gaps are recorded from the first byte.
await page.addInitScript(() => {
  window.__longTasks = [];
  new PerformanceObserver((list) => window.__longTasks.push(...list.getEntries().map((e) => ({ start: e.startTime, duration: e.duration }))))
    .observe({ type: 'longtask', buffered: true });
});

await page.goto(`${BASE}/auth/login`);
await page.fill('input[name="identifier"]', 'pwuser');
await page.fill('input[name="password"]', 'pw-secret');
await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

const html = await page.request.get(`${BASE}/annotation/${PROJECT}`);
const htmlBytes = (await html.body()).length;

await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'load', timeout: 600_000 });
await page.waitForFunction((sel) => [...document.querySelectorAll(sel)].some((i) => i.complete && i.naturalWidth > 0),
                           THUMB, { timeout: 600_000, polling: 50 });
const load = await page.evaluate(() => {
  const nav = performance.getEntriesByType('navigation')[0];
  return { domContentLoaded: Math.round(nav.domContentLoadedEventEnd), load: Math.round(nav.loadEventEnd), firstThumb: Math.round(performance.now()) };
});
const afterLoad = await metrics();

// Scroll the grid like a person flicking through it: a wheel event per frame or so.
const box = await page.locator(GRID).boundingBox();
await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
const scrollStart = await page.evaluate(() => {
  window.__frames = [];
  let last = performance.now();
  const tick = (now) => { window.__frames.push(now - last); last = now; if (window.__frames.length < 100_000) window.__raf = requestAnimationFrame(tick); };
  window.__raf = requestAnimationFrame(tick);
  return performance.now();
});
for (let i = 0; i < 150; i++) {
  await page.mouse.wheel(0, 1200);
  await page.evaluate(() => new Promise(requestAnimationFrame));
}
await settled(page);
const scroll = await page.evaluate((start) => {
  cancelAnimationFrame(window.__raf);
  const tasks = window.__longTasks.filter((t) => t.start >= start);
  const frames = window.__frames.slice(1);
  return {
    scrolledPx: Math.round(document.querySelector('#image-grid').scrollTop),
    longTasks: tasks.length,
    longestTaskMs: Math.round(Math.max(0, ...tasks.map((t) => t.duration))),
    frames: frames.length,
    framesOver50ms: frames.filter((f) => f > 50).length,
    p95FrameMs: Math.round(frames.sort((a, b) => a - b)[Math.floor(frames.length * 0.95)] ?? 0),
  };
}, scrollStart);
const afterScroll = await metrics();

// API latency per page, from the browser.
const api = await page.evaluate(async (project) => {
  const time = async (path) => {
    const t = performance.now();
    const r = await fetch(`/api/v1/projects/${project}${path}`);
    await r.arrayBuffer();
    return Math.round(performance.now() - t);
  };
  const first = await fetch(`/api/v1/projects/${project}/images/page?limit=200`).then((r) => r.json());
  return {
    'page 1 (200 rows)': await time('/images/page?limit=200'),
    'next page by cursor': await time(`/images/page?limit=200&after=${first.next_cursor}`),
    'jump to row 100,000': await time('/images/page?limit=200&offset=100000'),
    'last page': await time('/images/page?limit=200&offset=199800'),
    'status filter, deep': await time('/images/page?limit=200&status=pre_annotated&offset=20000'),
    'filename search': await time('/images/page?limit=200&search=bulk01999'),
    counts: await time('/images/counts'),
    position: await time('/images/position?filename=bulk0150000.png'),
  };
}, PROJECT);

const report = { htmlKB: Math.round(htmlBytes / 1024), load, afterLoad, scroll, afterScroll, apiMs: api };
console.log(JSON.stringify(report, null, 2));

const budgets = [
  ['first thumbnails within 3 s', load.firstThumb < 3000],
  ['the page carries no image list (< 200 KB)', htmlBytes < 200 * 1024],
  ['no long task over 50 ms while scrolling', scroll.longTasks === 0],
  ['the DOM stays small after scrolling (< 5,000 nodes)', afterScroll.nodes < 5000],
  ['every API page under 500 ms', Object.values(api).every((ms) => ms < 500)],
];
for (const [name, ok] of budgets) console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name}`);
await browser.close();
process.exit(budgets.every(([, ok]) => ok) ? 0 : 1);
