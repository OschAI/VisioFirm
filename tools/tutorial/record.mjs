/**
 * Record the VisioFirm tutorials as webm, for the wiki.
 *
 *   node tools/tutorial/record.mjs <output-dir> [chapter...]
 *
 * Expects a VisioFirm instance on VF_BASE (default http://127.0.0.1:8950)
 * with an account VF_USER / VF_PASS. Each chapter writes one .webm.
 *
 * Playwright names its recordings after an internal id, so each chapter runs
 * in its own context and the file is renamed on close.
 */

import { chromium } from 'playwright';
import { mkdir, readdir, rename, rm } from 'fs/promises';
import { join } from 'path';

import {
    chapter, click, clickZoomed, drag, dressStage, moveTo, say, type, wait, zoomOut, zoomTo,
} from './cinema.mjs';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8950';
const USER = process.env.VF_USER ?? 'demo';
const PASS = process.env.VF_PASS ?? 'demo-pass';
const SIZE = { width: 1440, height: 810 };   // 16:9, legible when embedded

const OUT = process.argv[2];
if (!OUT) {
    console.error('usage: node tools/tutorial/record.mjs <output-dir> [chapter...]');
    process.exit(2);
}

/** One recording: fresh context, fresh file, renamed on the way out. */
async function record(browser, name, body) {
    const raw = join(OUT, `.raw-${name}`);
    await rm(raw, { recursive: true, force: true });
    await mkdir(raw, { recursive: true });

    const context = await browser.newContext({
        viewport: SIZE,
        recordVideo: { dir: raw, size: SIZE },
        deviceScaleFactor: 1,
    });
    const page = await context.newPage();
    const problems = [];
    page.on('pageerror', (e) => problems.push(e.message));

    const started = Date.now();
    try {
        await body(page);
    } finally {
        await page.close();
        await context.close();
    }

    const [file] = (await readdir(raw)).filter((f) => f.endsWith('.webm'));
    const target = join(OUT, `${name}.webm`);
    await rm(target, { force: true });
    await rename(join(raw, file), target);
    await rm(raw, { recursive: true, force: true });

    const seconds = ((Date.now() - started) / 1000).toFixed(0);
    console.log(`  ${name}.webm  ${seconds}s` +
        (problems.length ? `  [page errors: ${problems.join('; ')}]` : ''));
    return problems;
}

async function signIn(page) {
    await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
    await page.fill('input[name="identifier"]', USER);
    await page.fill('input[name="password"]', PASS);
    await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);
    // Landing on the bare dashboard rather than ?flash=... keeps the sign-in
    // toast out of a recording that has moved on from signing in.
    await page.goto(`${BASE}/dashboard/`, { waitUntil: 'networkidle' });
    await dressStage(page, { title: 'VisioFirm' });
    await wait(page, 700);
}

async function openProject(page, folder) {
    await page.goto(`${BASE}/annotation/${folder}`, { waitUntil: 'networkidle' });
    await dressStage(page, { title: 'VisioFirm' });
    await wait(page, 900);
}

/** The canvas box, for drags expressed in fractions of it. */
async function canvasAt(page, fx, fy) {
    const box = await page.locator('#labeling-canvas').boundingBox();
    return { x: box.x + box.width * fx, y: box.y + box.height * fy };
}

// ---------------------------------------------------------------- chapters

const CHAPTERS = {
    async tour(page) {
        await signIn(page);
        await chapter(page, 'Getting started', 'A tour of VisioFirm',
                      'Projects, the editor, and getting your data out', 2600);

        await say(page, 'Every dataset is a <b>project</b>. The card shows its type and how far along it is.', 3400);
        await zoomTo(page, 300, 330, 1.45);
        await wait(page, 2200);
        await zoomOut(page);

        await say(page, 'Open one to start labelling.', 1800);
        await click(page, '.project-card[data-project="Highway_Traffic"]', { settle: 600 });
        await page.waitForURL(/annotation/, { timeout: 30000 });
        await page.waitForLoadState('networkidle');
        await dressStage(page, { title: 'VisioFirm' });
        await wait(page, 900);

        await say(page, 'Images arrive in a grid. Pick one, or let a model go first.', 3400);
        await wait(page, 1200);

        await say(page, 'Progress follows you back to the dashboard.', 2600);
        await say(page, null);
    },

    async annotate(page) {
        await signIn(page);
        await chapter(page, 'Chapter 1', 'Drawing annotations',
                      'Bounding boxes on a traffic dataset', 2600);
        await openProject(page, 'Highway_Traffic');

        await say(page, 'Click a thumbnail to open it in the editor.', 2400);
        await click(page, '#grid-thumbnails .grid-card:first-child', { settle: 2400 });
        await dressStage(page, { title: 'VisioFirm' });

        await say(page, 'Pick the class you are about to draw.', 2400);
        await clickZoomed(page, '.class-tag[data-class="car"]', { scale: 1.9 });

        await say(page, 'Drag on the image to draw a box.', 2200);
        const a = await canvasAt(page, 0.46, 0.58);
        const b = await canvasAt(page, 0.60, 0.80);
        await drag(page, a, b);
        await wait(page, 1200);

        await say(page, 'Switch class, then draw the next one. The tool stays selected.', 3000);
        await click(page, '.class-tag[data-class="truck"]');
        const c = await canvasAt(page, 0.14, 0.42);
        const d = await canvasAt(page, 0.35, 0.78);
        await drag(page, c, d);
        await wait(page, 1200);

        await say(page, 'The toolbar holds the rest: polygons, undo, zoom and save.', 3000);
        await zoomTo(page, SIZE.width - 60, 330, 1.7);
        await wait(page, 2600);
        await zoomOut(page);

        await say(page, '<b>Approve</b> saves the image and marks it reviewed.', 2800);
        await clickZoomed(page, '#approve-btn', { scale: 1.7, settle: 2200 });

        await say(page, 'The dot beside the thumbnail turns green once an image is done.', 3000);
        await zoomTo(page, 150, 240, 2.0);
        await wait(page, 2400);
        await zoomOut(page);
        await say(page, null);
    },

    async create(page) {
        await signIn(page);
        await chapter(page, 'Chapter 2', 'Creating a project',
                      'Classes, annotation type, and your images', 2600);

        await say(page, 'Start from the dashboard.', 1800);
        await clickZoomed(page, '.header .create-btn', { scale: 1.5, settle: 1600 });

        await say(page, 'Give it a name.', 1800);
        await type(page, '#project-name', 'Warehouse Pallets');

        await say(page, 'Then the classes. The order decides their numbering in a YOLO export.', 3400);
        await type(page, '#class-names', 'pallet, forklift, worker');

        await say(page, 'Or pick from the 80 COCO classes instead of typing.', 3000);
        await zoomTo(page, 720, 560, 1.4);
        await wait(page, 2200);
        await zoomOut(page);

        await say(page, 'Next, choose what you will be drawing.', 2400);
        await click(page, '#settings .next-btn', { settle: 1800 });

        await say(page, 'Seven types. This cannot be changed later, so it is worth a moment.', 3600);
        await wait(page, 1800);
        await clickZoomed(page, '.setup-btn[data-type="Bounding Box"]', { scale: 1.45, settle: 1400 });

        await say(page, 'Then drop in images, a folder, or a zip &mdash; and you are labelling.', 3400);
        await click(page, '#setup .next-btn', { settle: 2000 });
        await zoomTo(page, 720, 430, 1.3);
        await wait(page, 2600);
        await zoomOut(page);
        await say(page, null);
    },

    async threeD(page) {
        await signIn(page);
        await chapter(page, 'Chapter 3', 'Annotating in 3D',
                      'Metric boxes from a single photograph', 2800);
        await openProject(page, 'Depth_Scenes');

        await say(page, 'A 3D project starts from ordinary photographs.', 2800);
        await click(page, '#grid-thumbnails .grid-card:first-child', { settle: 2400 });
        await dressStage(page, { title: 'VisioFirm' });

        await say(page, 'It adds a view switch: the image, its depth, and the scene in 3D.', 3600);
        await zoomTo(page, SIZE.width - 300, 120, 1.7);
        await wait(page, 2400);
        await zoomOut(page);

        await say(page, 'A monocular model estimates depth in <b>metres</b> for every pixel.', 3400);
        await click(page, '.view-switch-btn[data-view="depth"]', { settle: 1200 });
        await page.waitForFunction(
            () => !document.querySelector('.view-switch-btn[data-view="depth"]').disabled,
            null, { timeout: 180000 });
        await wait(page, 2800);

        await say(page, 'That depth lifts the photograph into a point cloud you can orbit.', 3400);
        await click(page, '.view-switch-btn[data-view="3d"]', { settle: 1200 });
        await page.waitForFunction(
            () => !document.querySelector('.view-switch-btn[data-view="3d"]').disabled,
            null, { timeout: 180000 });
        await wait(page, 2600);

        const stage = await page.locator('#view3d-stage canvas').boundingBox();
        await say(page, 'Drag to orbit.', 2000);
        await drag(page,
            { x: stage.x + stage.width * 0.62, y: stage.y + stage.height * 0.5 },
            { x: stage.x + stage.width * 0.36, y: stage.y + stage.height * 0.42 },
            { steps: 34 });
        await wait(page, 1200);

        await say(page, 'Shift-click the cloud to place a box, then type its real size.', 3600);
        await page.keyboard.down('Shift');
        await moveTo(page, stage.x + stage.width * 0.5, stage.y + stage.height * 0.56);
        await page.mouse.click(stage.x + stage.width * 0.5, stage.y + stage.height * 0.56);
        await page.keyboard.up('Shift');
        await wait(page, 1400);

        await zoomTo(page, SIZE.width - 150, 300, 1.7);
        await say(page, 'Lengths are in metres, so a car really is about 4.5&nbsp;m long.', 3400);
        await page.locator('#box3d-length').fill('4.5');
        await page.locator('#box3d-length').dispatchEvent('change');
        await wait(page, 1600);
        await zoomOut(page);

        await say(page, 'Exports go to KITTI and nuScenes.', 2600);
        await say(page, null);
    },

    async export(page) {
        await signIn(page);
        await chapter(page, 'Chapter 4', 'Getting the data out',
                      'COCO, YOLO, Pascal VOC, masks and more', 2600);
        await openProject(page, 'Highway_Traffic');

        await say(page, 'Everything you label is exportable from the project toolbar.', 3000);
        await clickZoomed(page, '#export-images-btn, .export-btn, [id*="export"]', { scale: 1.45, settle: 2000 })
            .catch(async () => { await say(page, 'Use <b>Export</b> in the project toolbar.', 2400); });
        await wait(page, 2400);

        await say(page, 'Pick a format, choose your splits, and a zip downloads.', 3400);
        await wait(page, 1800);
        await say(page, null);
    },
};

// ------------------------------------------------------------------- main

const wanted = process.argv.slice(3);
const names = wanted.length ? wanted : Object.keys(CHAPTERS);
for (const name of names) {
    if (!CHAPTERS[name]) {
        console.error(`unknown chapter: ${name}. Known: ${Object.keys(CHAPTERS).join(', ')}`);
        process.exit(2);
    }
}

await mkdir(OUT, { recursive: true });
const browser = await chromium.launch({
    args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader', '--force-device-scale-factor=1'],
});

console.log(`recording ${names.length} chapter(s) into ${OUT}`);
let failures = 0;
for (const name of names) {
    try {
        const problems = await record(browser, name, CHAPTERS[name]);
        failures += problems.length;
    } catch (error) {
        console.error(`  ${name}: FAILED — ${error.message.split('\n')[0]}`);
        failures++;
    }
}
await browser.close();
process.exit(failures ? 1 : 0);
