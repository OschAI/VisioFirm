/**
 * Record the VisioFirm tutorials as webm, for the wiki.
 *
 *   node tools/tutorial/record.mjs <output-dir> [chapter...]
 *
 * Expects an instance on VF_BASE with an account VF_USER / VF_PASS, seeded by
 * `seed.py`, and VF_TARGETS pointing at the manifest it wrote. Each chapter
 * writes one .webm.
 *
 * The chapters run in order and share one server: `create` makes the project
 * the later ones annotate. Re-running a single chapter out of order will not
 * find what it expects.
 *
 * Playwright names its recordings after an internal id, so each chapter runs
 * in its own context and the file is renamed on close. Its captions are
 * written beside it as <name>.vtt (and <name>.chapters.vtt when it has
 * several chapters), so players can show or hide them.
 */

import { chromium } from 'playwright';
import { mkdir, readdir, readFile, rename, rm, writeFile } from 'fs/promises';
import { join } from 'path';

import {
    chapter, click, clickZoomed, drag, drawBox, dressStage, finishTracks, imagePoint, moveTo,
    say, shortcutsCard, spotlight, startTracks, type, wait, zoomOut, zoomTo,
} from './cinema.mjs';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8951';
const USER = process.env.VF_USER ?? 'demo';
const PASS = process.env.VF_PASS ?? 'demo-pass';
const SIZE = { width: 1440, height: 810 };   // 16:9, legible when embedded

const OUT = process.argv[2];
if (!OUT) {
    console.error('usage: node tools/tutorial/record.mjs <output-dir> [chapter...]');
    process.exit(2);
}

const manifest = JSON.parse(
    await readFile(process.env.VF_TARGETS ?? 'targets.json', 'utf8'));

const PROJECT = 'Street Scenes';
const FOLDER = 'Street_Scenes';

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
    startTracks(page);
    const problems = [];
    page.on('pageerror', (e) => problems.push(e.message));

    const started = Date.now();
    let text;
    try {
        await body(page);
    } finally {
        text = finishTracks(page);
        await page.close();
        await context.close();
    }
    for (const [suffix, content] of [['vtt', text.captions], ['chapters.vtt', text.chapters]]) {
        const path = join(OUT, `${name}.${suffix}`);
        await rm(path, { force: true });
        if (content) await writeFile(path, content);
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
    await wait(page, 1000);
}

/** Open an image from the grid and wait for the canvas to settle. */
/**
 * Open an image from the grid: the first one, or the one named. By name, not
 * by position -- the grid's order is not the upload order.
 */
async function openImage(page, name = null) {
    const card = name ? page.locator(`#grid-thumbnails .grid-card[data-id="${name}"]`)
                      : page.locator('#grid-thumbnails .grid-card').first();
    // The picture, not the card: the card's centre can fall on its caption.
    await click(page, card.locator('img'), { settle: 2200 });
    return page.evaluate(async () => {
        const g = await import('/static/js/globals.js');
        return (g.currentImageKey ?? '').split('/').pop();
    });
}

/** The ground-truth objects for the image currently on the canvas. */
function targetsFor(name) {
    return manifest.targets[name] ?? [];
}

/**
 * The seeded image with the largest single object, and that object.
 *
 * One-click segmentation is only convincing on a subject the model can
 * actually separate: an earlier take clicked the middle of a ground-truth box
 * around a small bird, and SAM quite reasonably returned the field behind it.
 */
function biggestSubject(names) {
    return names
        .map((name) => ({ name, target: (manifest.targets[name] ?? [])[0] }))
        .filter((entry) => entry.target)
        .sort((a, b) => b.target.width * b.target.height - a.target.width * a.target.height)[0];
}

/** Pick the class chip a box should be labelled with. */
async function chooseClass(page, label) {
    const chip = page.locator('.class-tag').filter({ hasText: new RegExp(`^${label}$`) }).first();
    if (await chip.count()) await click(page, chip, { settle: 300 });
}

/**
 * Pick the class the next new annotation gets. A chip relabels whatever is
 * selected, and a one-click result arrives selected: let go of it first, or
 * the chip renames it.
 */
async function classForNext(page, label) {
    await page.evaluate(async () => {
        (await import('/static/js/globals.js')).setSelectedAnnotation(null);
        (await import('/static/js/annotationDrawing.js')).drawImage();
    });
    await chooseClass(page, label);
}

// ---------------------------------------------------------------- chapters

const CHAPTERS = {
    /** Making a project: the four steps of the wizard, with real images. */
    async create(page) {
        await signIn(page);
        await chapter(page, 'Chapter 1', 'Creating a project',
                      'Name it, say what you are labelling, point it at your images');

        await say(page, 'Every dataset starts here.', 1400);
        await clickZoomed(page, '.header .create-btn', { scale: 1.4, settle: 1100 });

        await say(page, 'First, what the project is called.', 1200);
        await type(page, '#project-name', PROJECT);
        await type(page, '#description',
                   'Street photography, labelled for detection.');

        await say(page, 'Then the classes. Type them, <b>or pick from the 80 COCO classes</b>.', 2000);
        await type(page, '#class-names', 'person, car');
        await wait(page, 500);
        await type(page, '#class-search', 'bus', { delay: 110 });
        await wait(page, 700);
        const busChip = page.locator('#class-tags .class-tag').first();
        if (await busChip.count()) await clickZoomed(page, busChip, { scale: 1.5, settle: 700 });
        await say(page, null);
        await click(page, '#settings .next-btn', { settle: 800 });

        await say(page, 'The annotation type fixes what you can draw — and what you can export.', 2400);
        await clickZoomed(page, '.setup-btn[data-type="Bounding Box"]', { scale: 1.3, settle: 900 });
        await click(page, '#setup .next-btn', { settle: 800 });

        await say(page, 'Now the images. A folder, an archive, or drag them in.', 2000);
        await spotlight(page, '#drop-zone');
        await wait(page, 900);
        await spotlight(page, null);
        await page.setInputFiles('#file-input', manifest.street_dir);
        // The wizard writes "Upload complete!" into the progress area when the
        // last chunk lands. Waiting on the text rather than a fixed pause keeps
        // the clip as short as the upload actually is.
        await page.getByText(/Upload complete/i).first()
                  .waitFor({ timeout: 180000 }).catch(() => {});
        await wait(page, 1400);
        await say(page, `<b>${manifest.street.length} images</b> uploaded.`, 1600);
        await click(page, '#import .next-btn', { settle: 1000 });

        await say(page, 'A last look, and the project is made.', 1800);
        await click(page, '#project-form .create-btn', { settle: 1200 });
        await page.waitForTimeout(5000);
        // Creating the project navigates, which throws away the injected
        // cursor and caption; put the stage back before narrating again.
        await dressStage(page, { title: 'VisioFirm' });
        await wait(page, 600);
        await say(page, 'That is the project, ready to label.', 2200);
        await say(page, null);
        await wait(page, 900);
    },

    /** Drawing by hand: the boxes, the labels, undo, and moving between images. */
    async annotate(page) {
        await signIn(page);
        await chapter(page, 'Chapter 2', 'Annotating by hand',
                      'Drawing, labelling, correcting, and moving through the set');

        await say(page, 'Opening the project shows every image and how far it has got.', 2200);
        await click(page, page.locator('.project-card').filter({ hasText: PROJECT }).first(),
                    { settle: 2600 });
        await dressStage(page, { title: 'VisioFirm' });
        await wait(page, 800);

        const name = await openImage(page);
        const targets = targetsFor(name);
        await say(page, 'The toolbar picks the tool; the row underneath picks the class.', 2400);
        await spotlight(page, '.canvas-controls');
        await wait(page, 1200);
        await spotlight(page, '.class-selector');
        await wait(page, 1400);
        await spotlight(page, null);

        await say(page, 'Choose a class, then drag a box around the object.', 2200);
        await click(page, '#rect-mode', { settle: 400 });
        for (const target of targets.slice(0, 3)) {
            await chooseClass(page, target.label);
            await drawBox(page, target);
            await wait(page, 450);
        }
        await say(page, `<b>${Math.min(3, targets.length)} boxes</b>, each on a real object.`, 1900);

        // Mislabel one on purpose, then correct it: that is the real workflow.
        if (targets.length) {
            await say(page, 'Got the class wrong? Select the box and click the right one.', 2400);
            await click(page, '#select-mode', { settle: 400 });
            const first = targets[0];
            const centre = await imagePoint(page, first.x + first.width / 2,
                                            first.y + first.height / 2);
            await moveTo(page, centre.x, centre.y);
            await page.mouse.click(centre.x, centre.y);
            await wait(page, 700);
            const other = manifest.targets[name].find((t) => t.label !== first.label);
            await chooseClass(page, other ? other.label : first.label);
            await wait(page, 800);
            await say(page, 'And <b>Ctrl&nbsp;+&nbsp;Z</b> puts it back.', 1700);
            await page.keyboard.press('Control+z');
            await wait(page, 900);
        }

        await say(page, 'Save, then move on with the arrows — or the arrow keys.', 2400);
        await clickZoomed(page, '#save-btn', { scale: 1.5, settle: 1400 });
        await click(page, '#next-image-btn', { settle: 1800 });
        await say(page, 'The next image, ready to go.', 1700);
        await click(page, '#prev-image-btn', { settle: 1600 });

        await say(page, 'And back to the grid whenever you want the whole set.', 2200);
        await click(page, '#viewport-btn-annotation', { settle: 2000 });
        await say(page, null);
        await wait(page, 900);
    },

    /** The part that saves the time: let a model do the first pass. */
    async assist(page) {
        await signIn(page);
        await chapter(page, 'Chapter 3', 'Annotating with AI',
                      'Pre-annotate the set, keep what is right, fix what is not');

        await openProject(page, FOLDER);
        await say(page, 'Drawing every box by hand is the slow way. Let a model go first.', 2600);
        await clickZoomed(page, '#ai-preannotator-btn', { scale: 1.4, settle: 1200 });

        await say(page, 'Open-vocabulary models take any words you like. A pretrained one is faster.', 2600);
        await click(page, '#ai-preannotator-modal .pa-source[data-source="pretrained"]', { settle: 1200 });
        await page.selectOption('#custom-model-select', 'yolo26n.pt');
        await wait(page, 900);
        await click(page, '#pa-device [data-device="cuda"]', { settle: 700 });
        await say(page, 'Run it across the whole project.', 1700);
        await click(page, '#ai-preannotator-form button[type="submit"]', { settle: 1500 });

        await say(page, 'It works through every image.', 1500);
        // Poll the project rather than watching a label: the summary only
        // refreshes on the annotation view, so waiting for it on the grid sat
        // out the whole timeout and padded five minutes onto the recording.
        const deadline = Date.now() + 150000;
        while (Date.now() < deadline) {
            const images = await page.request
                .get(`${BASE}/api/v1/projects/${encodeURIComponent(PROJECT)}/images`)
                .then((r) => r.json()).catch(() => null);
            const items = images?.items ?? images ?? [];
            if (Array.isArray(items) && items.some((i) => i.predicted > 0)) break;
            await wait(page, 2500);
        }
        await wait(page, 1500);

        const image = await openImage(page);
        await say(page, 'Predictions come back as proposals, not as finished work.', 2400);
        await spotlight(page, '#annotation-summary');
        await wait(page, 1500);
        await spotlight(page, null);

        await say(page, 'The confidence threshold decides how much of it you even see.', 2400);
        await click(page, '#ai-menu-toggle', { settle: 700 });
        await spotlight(page, '#ai-menu-panel');
        const slider = await page.locator('#confidence-slider').boundingBox();
        for (const fraction of [0.15, 0.75, 0.4]) {
            const x = slider.x + slider.width * fraction;
            const y = slider.y + slider.height / 2;
            await moveTo(page, x, y);
            await page.mouse.click(x, y);
            await wait(page, 1100);
        }
        await spotlight(page, null);
        await page.keyboard.press('Escape');

        await say(page, 'Happy with them? <b>Blind Trust</b> accepts everything above a threshold.', 2800);
        await click(page, '#viewport-btn-annotation', { settle: 1600 });
        await clickZoomed(page, '#ai-blind-trust', { scale: 1.4, settle: 1200 });
        await type(page, '#confidence-threshold', '0.5');
        await click(page, '#blind-trust-form button[type="submit"]', { settle: 2600 });
        await say(page, 'Accepted. What is left is correcting, not drawing.', 2400);

        await openImage(page);
        await say(page, 'Select a box, pick the right class — the same as by hand.', 2600);
        await click(page, '#select-mode', { settle: 500 });
        const targets = targetsFor(image);
        if (targets.length) {
            const centre = await imagePoint(page, targets[0].x + targets[0].width / 2,
                                            targets[0].y + targets[0].height / 2);
            await moveTo(page, centre.x, centre.y);
            await page.mouse.click(centre.x, centre.y);
            await wait(page, 900);
            await chooseClass(page, targets[0].label);
            await wait(page, 900);
        }
        await clickZoomed(page, '#save-btn', { scale: 1.5, settle: 1500 });
        await say(page, null);
        await wait(page, 800);
    },

    /** One click, one mask: the segmentation assistant. */
    async segment(page) {
        await signIn(page);
        await chapter(page, 'Chapter 4', 'One-click segmentation',
                      'A polygon from a single click, without tracing it');

        await openProject(page, 'Animal_Shapes');
        const subject = biggestSubject(manifest.pets);
        await openImage(page, subject.name);
        await say(page, 'Tracing a polygon by hand is slow and never quite right.', 2600);

        await say(page, 'The <b>magic wand</b> asks a segmentation model on the server.', 2400);
        await clickZoomed(page, '#magic-mode', { scale: 1.4, settle: 1500 });
        // Picking the tool loads the model; the first click waits for it.
        await wait(page, 4000);

        const targets = targetsFor(subject.name)
            .slice()
            .sort((a, b) => b.width * b.height - a.width * a.height)
            .slice(0, 2);
        await say(page, 'Click the thing you want. That is the whole interaction.', 2600);
        for (const target of targets) {
            await classForNext(page, target.label);
            const point = await imagePoint(page, ...target.click);
            await moveTo(page, point.x, point.y);
            // Click at native scale -- see the warning on zoomTo. The push-in
            // comes after, to show the mask the click produced.
            await page.mouse.click(point.x, point.y);
            await page.waitForFunction(
                (want) => import('/static/js/globals.js')
                    .then((g) => g.annotations.filter((a) => a.type === 'polygon').length >= want),
                targets.indexOf(target) + 1, { timeout: 45000 },
            ).catch(() => {});
            await wait(page, 900);
            await zoomTo(page, point.x, point.y, 1.35);
            await wait(page, 1400);
            await zoomOut(page);
            await wait(page, 700);
        }
        await say(page, 'A polygon you can still edit, point by point.', 2200);
        await clickZoomed(page, '#save-btn', { scale: 1.5, settle: 1500 });
        await say(page, null);
        await wait(page, 800);
    },

    /** Depth from one photograph, and boxes that stand in it. */
    async threeD(page) {
        await signIn(page);
        await chapter(page, 'Chapter 5', 'Annotating in 3D',
                      'A metric box, from an ordinary photograph');

        await openProject(page, 'Street_Depth');
        // The biggest vehicle clear of the frame's edges (seed.py gives this
        // project the images that have one). COCO images are at most 640 px.
        const subject = manifest.depth
            .flatMap((name) => targetsFor(name).map((target) => ({ name, target })))
            .filter(({ target: t }) => t.label === 'car' || t.label === 'bus')
            .filter(({ target: t }) => t.x > 12 && t.y > 12 && t.x + t.width < 628)
            .sort((a, b) => b.target.width * b.target.height - a.target.width * a.target.height)[0];
        const photo = subject?.name
            ?? await page.locator('#grid-thumbnails .grid-card').first().getAttribute('data-id');
        // Warm the depth cache before the camera reaches it. The first estimate
        // on a cold install loads a 326M-parameter model and takes a couple of
        // minutes; the clip should show the interaction, not the wait. Every
        // estimate after the first is a few hundred milliseconds, which is what
        // a viewer will actually experience.
        await page.request.post(`${BASE}/api/v1/projects/Street Depth/images/${photo}/depth`,
                                { data: {}, timeout: 600000 }).catch(() => {});
        await openImage(page, photo);
        await say(page, 'A 3D project shows the same photograph three ways.', 2600);
        await spotlight(page, '.view-switch');
        await wait(page, 1300);
        await spotlight(page, null);

        await say(page, 'A model estimates depth for every pixel — in <b>metres</b>.', 2600);
        await click(page, '.view-switch-btn[data-view="depth"]', { settle: 1200 });
        await page.waitForFunction(
            () => !document.querySelector('.view-switch-btn[data-view="depth"]')?.disabled,
            null, { timeout: 240000 },
        ).catch(() => {});
        await wait(page, 2600);

        // One click on the photograph: a mask, lifted into a box by the depth.
        const car = subject?.target;
        if (car) {
            await click(page, '.view-switch-btn[data-view="image"]', { settle: 1200 });
            await say(page, 'Pick the <b>magic wand</b> and click an object.', 2400);
            await classForNext(page, car.label);
            await clickZoomed(page, '#magic-mode', { scale: 1.4, settle: 1500 });
            const point = await imagePoint(page, ...car.click);
            await moveTo(page, point.x, point.y);
            await page.mouse.click(point.x, point.y);
            await page.waitForFunction(
                () => import('/static/js/globals.js')
                    .then((g) => g.annotations.some((a) => a.type === 'box3d')),
                null, { timeout: 120000 },
            ).catch(() => {});
            await say(page, 'One click: the outline, lifted by the depth into a box in metres.', 2800);
            await zoomTo(page, point.x, point.y, 1.35);
            await wait(page, 1800);
            await zoomOut(page);
            await say(page, 'Turn it to sit on the object: yaw, pitch and roll.', 2400);
            await spotlight(page, '#box3d-rotate-bar');
            for (const step of ['15', '15', '-15']) {
                await click(page, `#box3d-rotate-bar [data-rotate="yaw"][data-step="${step}"]`,
                            { settle: 600 }).catch(() => {});
            }
            await spotlight(page, null);
            await wait(page, 800);
        }

        await say(page, 'And that depth lifts the image into a cloud you can orbit.', 2800);
        await click(page, '.view-switch-btn[data-view="3d"]', { settle: 1200 });
        await page.waitForFunction(
            () => !document.querySelector('.view-switch-btn[data-view="3d"]')?.disabled,
            null, { timeout: 240000 },
        ).catch(() => {});
        await wait(page, 2600);

        const stage = await page.locator('#view3d-stage canvas').boundingBox().catch(() => null);
        if (stage) {
            await say(page, 'Drag to orbit — the parallax is the depth.', 2400);
            await drag(page,
                { x: stage.x + stage.width * 0.52, y: stage.y + stage.height * 0.5 },
                { x: stage.x + stage.width * 0.34, y: stage.y + stage.height * 0.46 },
                { steps: 34 });
            await wait(page, 1200);

            await say(page, '<b>Shift</b>+click the cloud to stand a box in it.', 2600);
            await classForNext(page, 'car');
            const spot = { x: stage.x + stage.width * 0.46, y: stage.y + stage.height * 0.56 };
            await moveTo(page, spot.x, spot.y);
            await page.keyboard.down('Shift');
            await page.mouse.click(spot.x, spot.y);
            await page.keyboard.up('Shift');
            await wait(page, 1500);
        }

        await say(page, 'Its size and position are real metres, and editable.', 2600);
        await spotlight(page, '#view3d-panel').catch(() => {});
        await wait(page, 1600);
        await spotlight(page, null);
        await page.fill('#box3d-length', '4.6').catch(() => {});
        await page.dispatchEvent('#box3d-length', 'change').catch(() => {});
        await wait(page, 1400);

        await say(page, 'Export it as KITTI or nuScenes, in their own conventions.', 2600);
        await clickZoomed(page, '#save-btn', { scale: 1.5, settle: 1500 });
        await say(page, null);
        await wait(page, 800);
    },

    /** Video: the timeline, a box, and a tracker to carry it forward. */
    async video(page) {
        await signIn(page);
        await chapter(page, 'Chapter 6', 'Video and tracking',
                      'Annotate a frame, then let a tracker carry it');

        await openProject(page, 'Traffic_Clip');
        await say(page, 'A video project opens on its clips.', 1800);
        await click(page, page.locator('.video-item').first(), { settle: 3500 });
        await page.locator('#video-canvas').waitFor({ timeout: 60000 }).catch(() => {});
        await wait(page, 1500);
        await say(page, 'It comes in as frames, with a timeline under the canvas.', 2600);
        await spotlight(page, '#timeline-canvas').catch(() => {});
        await wait(page, 1600);
        await spotlight(page, null);

        await say(page, 'Scrub to the frame you want to start from.', 2200);
        const timeline = await page.locator('#timeline-canvas').boundingBox().catch(() => null);
        if (timeline) {
            for (const fraction of [0.18, 0.32]) {
                const x = timeline.x + timeline.width * fraction;
                await moveTo(page, x, timeline.y + timeline.height / 2);
                await page.mouse.click(x, timeline.y + timeline.height / 2);
                await wait(page, 1400);
            }
        }

        await say(page, 'Draw on it exactly as you would on a photograph.', 2400);
        await click(page, '#rect-mode', { settle: 500 }).catch(() => {});
        // The video page lists its classes as table cells, not as the chips
        // the image editor uses.
        const carCell = page.locator('.classes-bottom td').filter({ hasText: /^car$/ }).first();
        if (await carCell.count()) await click(page, carCell, { settle: 400 });

        // Fractions of the canvas, measured on this clip: the two cars ahead.
        // The frame is letterboxed inside the canvas, so these are not the
        // round numbers they would be for a full-bleed image.
        const canvas = await page.locator('#video-canvas').boundingBox().catch(() => null);
        const CARS = [
            { x0: 0.512, y0: 0.593, x1: 0.569, y1: 0.675 },
            { x0: 0.686, y0: 0.560, x1: 0.930, y1: 0.885 },
        ];
        if (canvas) {
            for (const car of CARS) {
                await drag(page,
                    { x: canvas.x + canvas.width * car.x0, y: canvas.y + canvas.height * car.y0 },
                    { x: canvas.x + canvas.width * car.x1, y: canvas.y + canvas.height * car.y1 });
                await wait(page, 800);
            }
        }

        await say(page, 'Then let a tracker carry the box through the rest of the clip.', 2800);
        if (await page.locator('#vf-tracker-btn').count()) {
            await clickZoomed(page, '#vf-tracker-btn', { scale: 1.35, settle: 1800 }).catch(() => {});
            await wait(page, 2200);
            await page.locator('#cancel-tracking').click().catch(() => {});
        }
        await wait(page, 1200);
        await say(page, 'One pass, and the whole clip is labelled.', 2400);
        await say(page, null);

        // The tutorial ends on the shortcuts, which is what a viewer comes back for.
        await wait(page, 600);
        await shortcutsCard(page, 5000);
    },
};

const names = process.argv.slice(3).filter((n) => n in CHAPTERS);
const chosen = names.length ? names : Object.keys(CHAPTERS);

await mkdir(OUT, { recursive: true });
const browser = await chromium.launch({
    args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader',
           '--font-render-hinting=none'],
});
console.log(`recording ${chosen.length} chapter(s) into ${OUT}`);
let failed = 0;
for (const name of chosen) {
    failed += (await record(browser, name, CHAPTERS[name])).length;
}
await browser.close();
process.exit(failed ? 1 : 0);
