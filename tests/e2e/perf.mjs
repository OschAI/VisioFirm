/**
 * How fast the pages open, measured on a seeded server of its own: a project
 * of 10,000 images, 1,000 objects on each of the first three.
 *
 *     npm run perf [-- --strict] [-- --runs 5]
 *
 * Every page is opened cold (nothing cached), warm (a second time in the same
 * browser) and far (cold again, over 20 Mbit/s with 40 ms each way), and the
 * medians are printed with the requests and the bytes; for moving and zooming a
 * picture of 1,000 objects, the time a frame takes the page. The machine's load is
 * printed with them: numbers of two runs compare only on a machine as busy.
 * Above a budget it exits with 1 only when `--strict` asks.
 */
import { mkdirSync, mkdtempSync, rmSync } from 'node:fs';
import { loadavg, tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { end, serve } from './server.mjs';
import { launch, settled } from './waits.mjs';

const { values } = parseArgs({ options: { strict: { type: 'boolean' }, runs: { type: 'string', default: '5' } } });
const RUNS = Number(values.runs);
const PORT = Number(process.env.E2E_PORT ?? 9200);
const BASE = `http://127.0.0.1:${PORT}`;
const FAR = { offline: false, latency: 40, downloadThroughput: 20e6 / 8, uploadThroughput: 20e6 / 8 };

/** Budgets, in ms. */
const BUDGETS = [
    ['image editor', 'warm', 500], ['next image', 'warm', 100],
    // 60 frames a second.
    ['a frame of a pan', 'warm', 16.7], ['a frame of a zoom', 'warm', 16.7],
];

const pictureShown = (name) => document.querySelector('.image-info-text')?.textContent.startsWith(`${name} `);
const thumbnail = () => [...document.querySelectorAll('#image-grid .vb-thumb')].some((i) => i.complete && i.naturalWidth > 0);

/** The time in the page, from its navigation, at which `ready` holds: looked at once per frame. */
async function at(page, ready, arg) {
    await page.waitForFunction(ready, arg, { polling: 'raf', timeout: 60_000 });
    return page.evaluate(() => performance.now());
}

async function openEditor(page) {
    await page.goto(`${BASE}/annotation/Large`, { waitUntil: 'commit' });
    await at(page, thumbnail);
    const names = await page.evaluate(() => {
        const files = [...document.querySelectorAll('#image-grid .vb-cell')].map((cell) => cell.dataset.tip);
        document.querySelector('#image-grid .vb-thumb').click();
        return files;
    });
    return { ms: await at(page, pictureShown, names[0]), names };
}

/** What is opened, and when it is there to work with. */
const PAGES = {
    'project page': async (page) => {
        await page.goto(`${BASE}/annotation/Large`, { waitUntil: 'commit' });
        return at(page, thumbnail);
    },
    'image editor': async (page) => (await openEditor(page)).ms,
    'video editor': async (page) => {
        await page.goto(`${BASE}/annotation/VideoDemo`, { waitUntil: 'commit' });
        await at(page, () => document.querySelector('.video-item') !== null && document.readyState === 'complete');
        await page.evaluate(() => document.querySelector('.video-item').click());
        return at(page, () => !['0', ''].includes(document.querySelector('#frame-total')?.textContent ?? '')
            && document.querySelector('#loading-overlay')?.hidden);
    },
    '3D scene': async (page) => {
        await page.goto(`${BASE}/annotation/Room3D`, { waitUntil: 'commit' });
        await at(page, () => document.querySelector('#image-grid .vb-cell:not(.is-loading)') !== null);
        await page.evaluate(() => document.querySelector('#image-grid .vb-cell').click());
        return at(page, () => Boolean(document.getElementById('view3d-stage')?.dataset.geometries));
    },
    dashboard: async (page) => {
        await page.goto(`${BASE}/dashboard/`, { waitUntil: 'commit' });
        return at(page, () => document.readyState === 'complete');
    },
};

/** Whole milliseconds, but for what takes less than a frame. */
const shown = (ms) => (ms < 17 ? ms.toFixed(1) : Math.round(ms));
const median = (numbers) => numbers.toSorted((a, b) => a - b)[Math.floor(numbers.length / 2)];
const results = {};
const note = (name, phase, sample) => ((results[name] ??= {})[phase] ??= []).push(sample);

/** Open a page and count what it asked of the server. */
async function measure(context, name, phase) {
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    await cdp.send('Network.enable');
    if (phase === 'far') await cdp.send('Network.emulateNetworkConditions', FAR);
    const asked = new Map();
    let bytes = 0;
    cdp.on('Network.requestWillBeSent', ({ requestId, request }) => {
        if (request.url.startsWith('http')) asked.set(requestId, false);
    });
    // What the browser had: it asked the server nothing.
    cdp.on('Network.requestServedFromCache', ({ requestId }) => asked.set(requestId, true));
    cdp.on('Network.responseReceived', ({ requestId, response }) => {
        if (response.fromDiskCache || response.fromPrefetchCache) asked.set(requestId, true);
    });
    cdp.on('Network.loadingFinished', ({ requestId, encodedDataLength }) => {
        if (asked.has(requestId)) bytes += encodedDataLength;
    });
    const ms = await PAGES[name](page);
    await settled(page);
    note(name, phase, { ms, bytes, requests: [...asked.values()].filter((cached) => !cached).length });
    await page.close();
}

async function nextImage(context) {
    const page = await context.newPage();
    const { names } = await openEditor(page);
    for (const name of names.slice(0, 3)) {
        const { annotations } = await (await context.request.get(`${BASE}/api/v1/projects/Large/images/${name}/annotations`)).json();
        if (annotations.length !== 1000) throw new Error(`${name} has ${annotations.length} objects, not 1,000`);
    }
    for (const name of names.slice(1, 3)) {
        await settled(page);
        const started = await page.evaluate(() => {
            const now = performance.now();
            document.getElementById('next-image-btn').click();
            return now;
        });
        note('next image', 'warm', { ms: await at(page, pictureShown, name) - started });
    }
    await page.close();
}

/** What a frame costs the page while the picture is dragged, zoomed in, and while it is zoomed. */
async function frames(context) {
    const page = await context.newPage();
    await openEditor(page);
    await settled(page);
    const cdp = await context.newCDPSession(page);
    await cdp.send('Performance.enable');
    const busy = async () => (await cdp.send('Performance.getMetrics')).metrics.find(({ name }) => name === 'TaskDuration').value * 1000;
    const run = (kind) => page.evaluate(async (what) => {
        const canvas = document.getElementById('labeling-canvas');
        const { left, top } = canvas.getBoundingClientRect();
        const send = (Type, name, x, y, more) => canvas.dispatchEvent(new Type(name,
            { bubbles: true, cancelable: true, shiftKey: true, clientX: left + x, clientY: top + y, ...more }));
        const turn = (deltaY) => send(WheelEvent, 'wheel', 400, 300, { shiftKey: false, deltaY });
        if (what === 'pan') {
            for (let i = 0; i < 6; i++) turn(-100);
            send(MouseEvent, 'mousedown', 400, 300);
        }
        for (let i = 0; i < 60; i++) {
            if (what === 'pan') send(MouseEvent, 'mousemove', 400 + 90 * Math.sin(i / 8), 300 + 60 * Math.cos(i / 8));
            else turn(i % 20 < 10 ? -100 : 100);
            await new Promise((next) => { requestAnimationFrame(next); });
        }
        send(MouseEvent, 'mouseup', 400, 300);
    }, kind);
    for (const kind of ['zoom', 'pan']) {
        const from = await busy();
        await run(kind);
        note(`a frame of a ${kind}`, 'warm', { ms: (await busy() - from) / 60 });
    }
    await page.close();
}

const folder = mkdtempSync(join(tmpdir(), 'visiofirm-perf-'));
const weights = resolve(process.env.VF_WEIGHTS ?? join(folder, 'weights'));
mkdirSync(weights, { recursive: true });
const server = await serve('perf', PORT, folder, weights, { E2E_LARGE: '10000', E2E_OBJECTS: '1000' });
const browser = await launch();
const signedIn = await browser.newContext();
await signedIn.request.post(`${BASE}/auth/login`, { form: { identifier: 'pwuser', password: 'pw-secret' } });
const storageState = await signedIn.storageState();
const before = loadavg()[0];
for (let run = 0; run < RUNS; run++) {
    for (const name of Object.keys(PAGES)) {
        const context = await browser.newContext({ storageState, viewport: { width: 1440, height: 900 } });
        await measure(context, name, 'cold');
        await measure(context, name, 'warm');
        if (name === 'image editor') {
            await nextImage(context);
            await frames(context);
        }
        await context.close();
        const far = await browser.newContext({ storageState, viewport: { width: 1440, height: 900 } });
        await measure(far, name, 'far');
        await far.close();
    }
}
await browser.close();
await end(server);
rmSync(folder, { recursive: true, force: true });

console.log(`Medians of ${RUNS} runs, load ${before.toFixed(1)} to ${loadavg()[0].toFixed(1)}\n`);
console.log('| Page | Opened | Time | Requests | Received |\n|---|---|---|---|---|');
for (const [name, phases] of Object.entries(results)) {
    for (const [phase, samples] of Object.entries(phases)) {
        const of = (key) => median(samples.map((sample) => sample[key]));
        const sizes = samples[0].requests === undefined ? ' | ' : `${of('requests')} | ${Math.round(of('bytes') / 1024).toLocaleString('en')} KB`;
        console.log(`| ${name} | ${phase} | ${shown(of('ms'))} ms | ${sizes} |`);
    }
}
let over = 0;
console.log('');
for (const [name, phase, budget] of BUDGETS) {
    const ms = median(results[name][phase].map((sample) => sample.ms));
    if (ms > budget) over++;
    console.log(`${ms > budget ? 'OVER' : 'ok  '} ${name}, ${phase}: ${shown(ms)} ms of ${budget}`);
}
process.exit(over && values.strict ? 1 : 0);
