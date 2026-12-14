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
import { spawn } from 'child_process';
import { createHmac } from 'crypto';
import { readdirSync, readFileSync, writeFileSync } from 'fs';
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
// The grid and Codex chapters' project: unlabelled images, seeded by seed.py.
const SURVEY = 'City_Survey';
// The project-settings chapter's throwaway project, in the "Field Team" organisation.
const PILOT = 'Pilot_Run';
// The semantic chapter's street photographs: the first, two buses and a car, is the one worked on.
const SEMANTIC_IMAGES = ['000000463730.jpg', '000000017627.jpg', '000000462565.jpg', '000000296649.jpg'];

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

async function signIn(page, base = BASE) {
    await page.goto(`${base}/auth/login`, { waitUntil: 'networkidle' });
    await page.fill('input[name="identifier"]', USER);
    await page.fill('input[name="password"]', PASS);
    await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);
    // Landing on the bare dashboard rather than ?flash=... keeps the sign-in
    // toast out of a recording that has moved on from signing in.
    await page.goto(`${base}/dashboard/`, { waitUntil: 'networkidle' });
    await dressStage(page, { title: 'VisioFirm' });
    await wait(page, 700);
}

/** The code an authenticator app shows for this base32 secret (RFC 6238: SHA-1, 6 digits, 30 s). */
function totp(secret, offset = 0) {
    const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
    let bits = '';
    for (const char of secret.replace(/=+$/, '')) bits += alphabet.indexOf(char).toString(2).padStart(5, '0');
    const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
    const counter = Buffer.alloc(8);
    counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000) + offset));
    const mac = createHmac('sha1', key).update(counter).digest();
    const at = mac[mac.length - 1] & 0xf;
    return String((mac.readUInt32BE(at) & 0x7fffffff) % 1_000_000).padStart(6, '0');
}

async function openProject(page, folder) {
    await page.goto(`${BASE}/annotation/${folder}`, { waitUntil: 'networkidle' });
    await dressStage(page, { title: 'VisioFirm' });
    await page.locator('#image-grid .vb-cell:not(.is-loading)').first()
              .waitFor({ timeout: 15000 }).catch(() => {});
    await wait(page, 1000);
}

/**
 * Open an image from the browser: the first one, or the one named. By name,
 * not by position -- the order is not the upload order.
 */
async function openImage(page, name = null) {
    const cell = name ? page.locator(`#image-grid .vb-cell[title="${name}"]`)
                      : page.locator('#image-grid .vb-cell:not(.is-loading)').first();
    // The picture, not the cell: the cell's centre can fall on its caption.
    await click(page, cell.locator('.vb-thumb'), { settle: 2200 });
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

/** Pick the class button a box should be labelled with. */
async function chooseClass(page, label) {
    const button = page.locator(`#class-tags-container .class-tag[data-class="${label}"] .class-tag-label`);
    if (await button.count()) await click(page, button, { settle: 300 });
}

/**
 * Pick the class the next new annotation gets. A class button relabels
 * whatever is selected, and a one-click result arrives selected: let go of it
 * first, or the button renames it.
 */
async function classForNext(page, label) {
    await page.evaluate(async () => {
        (await import('/static/js/globals.js')).setSelectedAnnotation(null);
        (await import('/static/js/annotationDrawing.js')).drawImage();
    });
    await chooseClass(page, label);
}

/** Set a range input by clicking its track, at a fraction of its width. */
async function slide(page, selector, fraction) {
    const box = await page.locator(selector).boundingBox();
    if (!box) return;
    const x = box.x + box.width * fraction;
    const y = box.y + box.height / 2;
    await moveTo(page, x, y);
    await page.mouse.click(x, y);
    await wait(page, 700);
}

/**
 * Open-vocabulary scores run low, and the editor hides predictions under the
 * project's review threshold: lower the filter so every proposal shows.
 */
async function showAllPredictions(page) {
    await click(page, '#prediction-filter-toggle', { settle: 600 });
    await slide(page, '#pf-confidence', 0.04);
    await page.keyboard.press('Escape');
    await wait(page, 400);
}

// ---------------------------------------------------------------- chapters

const CHAPTERS = {
    /** Making a project: the type, the form and real images, on the new-project page. */
    async create(page) {
        await signIn(page);
        await chapter(page, 'Chapter 1', 'Creating a project',
                      'Name it, say what you are labelling, point it at your images');

        await say(page, 'Every dataset starts here.', 1400);
        await Promise.all([page.waitForURL(/\/projects\/new$/),
                           click(page, '#new-project-btn', { settle: 200 })]);
        // A new page: put the cursor and caption back.
        await dressStage(page, { title: 'VisioFirm' });

        await say(page, 'On the left, every kind of project, grouped and searchable.', 2200);
        await spotlight(page, '.np-list');
        await wait(page, 1200);
        await spotlight(page, null);
        await clickZoomed(page, '.np-row[data-type="Bounding Box"]', { scale: 1.3, settle: 900 });
        await say(page, 'The preview shows what the type draws, and the formats it exports. It is fixed for good.', 2600);
        await spotlight(page, '#task-hero');
        await wait(page, 1400);
        await spotlight(page, null);

        await say(page, 'Below it, <b>Set up your project</b>: first, its name.', 1400);
        await page.fill('#project-name', '');
        await type(page, '#project-name', PROJECT);
        await type(page, '#description', 'Street photography, labelled for detection.');

        await say(page, 'Then the classes. Type them, <b>or pick from the 80 COCO classes</b>.', 2000);
        await type(page, '#class-names', 'person, car');
        await wait(page, 500);
        await type(page, '#class-picker .class-search', 'bus', { delay: 110 });
        await wait(page, 700);
        const bus = page.locator('#class-picker .class-suggestion', { hasText: /^bus$/ }).first();
        if (await bus.count()) await clickZoomed(page, bus, { scale: 1.5, settle: 700 });
        await say(page, null);

        await say(page, 'Now the data: images, a folder, or a zip or tar archive, labels included.', 2400);
        await spotlight(page, '#create-zone .drop-zone');
        await wait(page, 900);
        await spotlight(page, null);
        const files = readdirSync(manifest.street_dir).map((f) => join(manifest.street_dir, f));
        await page.setInputFiles('#create-zone input[data-files]', files);
        // The label reads "N files ready to import" once the last chunk lands.
        // Waiting on it rather than a fixed pause keeps the clip as short as
        // the upload actually is.
        await page.locator('#create-zone [data-label]', { hasText: /ready to import/ })
                  .waitFor({ timeout: 180000 }).catch(() => {});
        await wait(page, 1000);
        await say(page, `<b>${files.length} images</b> uploaded, and the project is made.`, 1800);
        await Promise.all([page.waitForNavigation({ timeout: 120000 }),
                           click(page, '#create-btn', { settle: 200 })]);
        await page.waitForLoadState('networkidle');
        await page.locator(`.project-card[data-project="${FOLDER}"]`).waitFor({ timeout: 60000 });
        // Creating the project reloads the dashboard, which throws away the
        // injected cursor and caption; put the stage back before narrating again.
        await dressStage(page, { title: 'VisioFirm' });
        await wait(page, 600);
        await say(page, 'That is the project, ready to label.', 1200);
        await spotlight(page, `.project-card[data-project="${FOLDER}"]`);
        await wait(page, 1400);
        await spotlight(page, null);
        await say(page, 'The gear beside it opens its settings; more on that later.', 2200);
        await spotlight(page, `.project-card[data-project="${FOLDER}"] .project-settings`);
        await wait(page, 1200);
        await spotlight(page, null);
        await say(page, null);
        await wait(page, 900);
    },

    /** Drawing by hand: the image browser, boxes, labels, undo, moving through the set. */
    async annotate(page) {
        await signIn(page);
        await chapter(page, 'Chapter 2', 'Annotating by hand',
                      'The image browser, drawing, labelling, correcting');

        await say(page, 'Opening the project shows every image and how far it has got.', 2200);
        await click(page, `.project-card[data-project="${FOLDER}"] .project-images`, { settle: 2600 });
        await dressStage(page, { title: 'VisioFirm' });
        await page.locator('#image-grid .vb-cell:not(.is-loading)').first()
                  .waitFor({ timeout: 15000 }).catch(() => {});
        await wait(page, 800);
        await say(page, 'It pages through the set, so a hundred thousand images open as fast as ten.', 2600);
        await spotlight(page, '#status-filter');
        await wait(page, 1500);
        await spotlight(page, null);
        // Part of a name: COCO's all start with the same run of zeros.
        await type(page, '#image-search', manifest.street[0].replace('.jpg', '').slice(-5), { delay: 90 });
        await wait(page, 1800);
        await page.fill('#image-search', '');
        await page.dispatchEvent('#image-search', 'input');
        await wait(page, 900);

        const name = await openImage(page);
        const targets = targetsFor(name);
        await say(page, 'The toolbar picks the tool; the buttons underneath pick the class.', 2400);
        await spotlight(page, '.canvas-controls');
        await wait(page, 1200);
        await spotlight(page, '#class-tags-container');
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
            const other = targets.find((t) => t.label !== first.label);
            await chooseClass(page, other ? other.label : 'bus');
            await wait(page, 800);
            await say(page, 'And <b>Ctrl&nbsp;+&nbsp;Z</b> puts it back.', 1700);
            await page.keyboard.press('Control+z');
            await wait(page, 900);
        }

        await say(page, 'Save, then move on with the arrows — or the arrow keys.', 2400);
        await clickZoomed(page, '#save-btn', { scale: 1.5, settle: 1400 });
        await click(page, '#next-image-btn', { settle: 1800 });
        await say(page, 'The strip on the left jumps anywhere in the set.', 2000);
        await spotlight(page, '.images-list');
        await wait(page, 1400);
        await spotlight(page, null);
        await click(page, '#prev-image-btn', { settle: 1600 });

        await say(page, 'And back to the grid whenever you want the whole set.', 2200);
        await click(page, '#viewport-btn-annotation', { settle: 2000 });
        await say(page, null);
        await openImage(page, name);
        await wait(page, 600);
        // The editor's own shortcut list, read off the page.
        await shortcutsCard(page, 5000);
    },

    /** The part that saves the time: let a model do the first pass. */
    async assist(page) {
        await signIn(page);
        await chapter(page, 'Chapter 3', 'Annotating with AI',
                      'Pre-annotate the set, keep what is right, fix what is not');

        await openProject(page, FOLDER);
        await say(page, 'Drawing every box by hand is the slow way. Let a model go first.', 2600);
        await clickZoomed(page, '#ai-preannotator-btn', { scale: 1.4, settle: 1200 });

        await say(page, 'Open-vocabulary models take any words you like. A COCO model is faster.', 2600);
        await click(page, '#ai-preannotator-modal .pa-source[data-source="pretrained"]', { settle: 1200 });
        await page.selectOption('#custom-model-select', 'rtdetr-v2-r18');
        await wait(page, 900);
        await click(page, '#pa-device [data-device="cuda"]', { settle: 700 });
        await say(page, 'Run it across the whole project.', 1700);
        await click(page, '#ai-preannotator-form button[type="submit"]', { settle: 1500 });

        await say(page, 'It works through every image, as a background job.', 1500);
        // Poll the project rather than a label on the page: the clip should
        // be as long as the job, not as long as a fixed timeout.
        const deadline = Date.now() + 150000;
        while (Date.now() < deadline) {
            const images = await page.request
                .get(`${BASE}/api/v1/projects/${FOLDER}/images?status=pre_annotated`)
                .then((r) => r.json()).catch(() => null);
            const items = images?.items ?? images ?? [];
            if (Array.isArray(items) && items.length >= manifest.street.length - 1) break;
            await wait(page, 2500);
        }
        await page.keyboard.press('Escape');
        await openProject(page, FOLDER);
        await say(page, 'The browser follows: these images are now <b>To review</b>.', 2200);
        await spotlight(page, '#status-filter');
        await wait(page, 1500);
        await spotlight(page, null);

        const image = await openImage(page, manifest.street[1]);
        await say(page, 'Predictions come back as proposals, drawn dashed, not as finished work.', 2600);
        await spotlight(page, '#prediction-filter-toggle');
        await wait(page, 1500);
        await spotlight(page, null);

        await say(page, 'The confidence filter decides how much of it you even see.', 2400);
        await click(page, '#prediction-filter-toggle', { settle: 700 });
        await spotlight(page, '#prediction-filter-panel');
        for (const fraction of [0.15, 0.75, 0.4]) await slide(page, '#pf-confidence', fraction);
        await spotlight(page, null);
        await page.keyboard.press('Escape');

        await say(page, 'Happy with them? <b>Accept predictions</b> keeps everything above a threshold.', 2800);
        await click(page, '#viewport-btn-annotation', { settle: 1600 });
        await clickZoomed(page, '#ai-blind-trust', { scale: 1.4, settle: 1200 });
        await page.fill('#confidence-threshold', '');
        await type(page, '#confidence-threshold', '0.5');
        await click(page, '#blind-trust-form button[type="submit"]', { settle: 2600 });
        await say(page, 'Accepted. What is left is correcting, not drawing.', 2400);

        await openImage(page, image);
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

    /** A class for every pixel: a scene model's label map, corrected with SAM, the brush and the fill. */
    async semantic(page) {
        await signIn(page);
        await chapter(page, 'Chapter 4b', 'Semantic segmentation',
                      'A class for every pixel, proposed by a model and painted by you');

        await say(page, 'A <b>Semantic segmentation</b> project labels every pixel: road, sky, building, car.', 2600);
        await Promise.all([page.waitForURL(/\/projects\/new$/),
                           click(page, '#new-project-btn', { settle: 200 })]);
        await dressStage(page, { title: 'VisioFirm' });
        await clickZoomed(page, '.np-row[data-type="Semantic Segmentation"]', { scale: 1.3, settle: 900 });
        await spotlight(page, '#task-hero');
        await wait(page, 1200);
        await spotlight(page, null);
        await page.fill('#project-name', '');
        await type(page, '#project-name', 'Street Labels');
        await type(page, '#class-names', 'road, sky, building, tree, car, bus, person');
        const files = SEMANTIC_IMAGES.map((f) => join(manifest.street_dir, f));
        await page.setInputFiles('#create-zone input[data-files]', files);
        await page.locator('#create-zone [data-label]', { hasText: /ready to import/ })
                  .waitFor({ timeout: 180000 }).catch(() => {});
        await Promise.all([page.waitForNavigation({ timeout: 120000 }),
                           click(page, '#create-btn', { settle: 200 })]);
        await page.waitForLoadState('networkidle');

        await openProject(page, 'Street_Labels');
        await say(page, 'A scene model goes first: it gives every pixel one of 150 classes.', 2400);
        await clickZoomed(page, '#ai-preannotator-btn', { scale: 1.4, settle: 1200 });
        await click(page, '#ai-preannotator-modal .pa-source[data-source="pretrained"]', { settle: 1200 });
        await page.selectOption('#custom-model-select', 'upernet-convnext-tiny');
        await spotlight(page, '#custom-model-select');
        await say(page, 'Only the classes named like yours are kept.', 2200);
        await spotlight(page, null);
        await click(page, '#pa-device [data-device="cuda"]', { settle: 700 });
        await click(page, '#ai-preannotator-form button[type="submit"]', { settle: 1500 });
        const deadline = Date.now() + 300000;
        while (Date.now() < deadline) {
            const images = await page.request
                .get(`${BASE}/api/v1/projects/Street_Labels/images?status=pre_annotated`)
                .then((r) => r.json()).catch(() => null);
            if (Array.isArray(images) && images.length >= SEMANTIC_IMAGES.length) break;
            await wait(page, 2500);
        }
        await page.keyboard.press('Escape');
        await openProject(page, 'Street_Labels');

        const image = SEMANTIC_IMAGES[0];
        await openImage(page, image);
        await say(page, 'Its label map arrives as a proposal, drawn fainter, until you accept it.', 2600);
        await clickZoomed(page, '#approve-btn', { scale: 1.4, settle: 1500 });
        await say(page, 'Accepted. Now correct it.', 1600);

        const buses = targetsFor(image).filter((t) => t.label === 'bus');
        await say(page, 'The <b>one-click</b> tool fills what SAM finds with the class you pick.', 2400);
        await clickZoomed(page, '#magic-mode', { scale: 1.4, settle: 1500 });
        await wait(page, 3000);
        for (const target of buses) {
            await chooseClass(page, target.label);
            const point = await imagePoint(page, target.x + target.width / 2, target.y + target.height / 2);
            await moveTo(page, point.x, point.y);
            await page.mouse.click(point.x, point.y);
            await wait(page, 1800);
        }

        // The model left the bus's shadow on the road unlabelled: it shows through, dark.
        await say(page, 'What the model left out shows through. The <b>fill</b> bucket takes a gap in one click.', 2600);
        await click(page, '#fill-mode', { settle: 500 });
        await chooseClass(page, 'road');
        const shadow = await imagePoint(page, 433, 256);
        await zoomTo(page, shadow.x, shadow.y, 1.6);
        await zoomOut(page);
        await moveTo(page, shadow.x, shadow.y);
        await page.mouse.click(shadow.x, shadow.y);
        await wait(page, 1500);

        await say(page, 'The <b>brush</b>, with <b>Unlabelled only</b>: it paints round what is labelled.', 2600);
        await click(page, '#brush-mode', { settle: 500 });
        await click(page, '#mask-only-unlabelled', { settle: 500 });
        for (let i = 0; i < 6; i++) await page.keyboard.press(']');
        await drag(page, await imagePoint(page, 370, 282), await imagePoint(page, 636, 282), { steps: 40 });
        await wait(page, 1200);

        await say(page, 'Every stroke is one undo step, saved when you let go. <b>Ctrl+Z</b>, <b>Ctrl+Y</b>.', 2000);
        await page.keyboard.press('Control+z');
        await wait(page, 1300);
        await page.keyboard.press('Control+y');
        await wait(page, 1300);
        await say(page, 'Fade the map, or show it as outlines, to check its edges.', 2000);
        await slide(page, '#mask-opacity', 0.25);
        await page.selectOption('#mask-render', 'outline');
        await wait(page, 1600);
        await page.selectOption('#mask-render', 'outline_fill');
        await slide(page, '#mask-opacity', 0.6);
        await clickZoomed(page, '#save-btn', { scale: 1.5, settle: 1500 });

        await say(page, 'It exports as label PNGs, Pascal VOC style, or COCO masks.', 2400);
        await click(page, '#viewport-btn-annotation', { settle: 1200 });
        await clickZoomed(page, '#export-btn', { scale: 1.4, settle: 1200 });
        await spotlight(page, '#export-modal .format-options');
        await wait(page, 1800);
        await spotlight(page, null);
        await page.keyboard.press('Escape');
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
            ?? await page.locator('#image-grid .vb-cell').first().getAttribute('title');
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
        // The view buttons stay disabled until the depth map has loaded.
        await page.waitForFunction(
            () => !document.querySelector('.view-switch-btn[data-view="depth"]')?.disabled,
            null, { timeout: 240000 },
        ).catch(() => {});
        await click(page, '.view-switch-btn[data-view="depth"]', { settle: 1200 });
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
        await page.waitForFunction(
            () => !document.querySelector('.view-switch-btn[data-view="3d"]')?.disabled,
            null, { timeout: 240000 },
        ).catch(() => {});
        await click(page, '.view-switch-btn[data-view="3d"]', { settle: 1200 });
        await wait(page, 2600);

        const stage = await page.locator('#view3d-stage > canvas').boundingBox().catch(() => null);
        if (stage) {
            await say(page, 'Stood on the floor it shows. Drag to orbit — the parallax is the depth.', 2400);
            await drag(page,
                { x: stage.x + stage.width * 0.52, y: stage.y + stage.height * 0.5 },
                { x: stage.x + stage.width * 0.34, y: stage.y + stage.height * 0.46 },
                { steps: 34 });
            await wait(page, 1200);

            await say(page, 'With the <b>3D box</b> tool, a click on the cloud stands a box in it.', 2600);
            await classForNext(page, 'car');
            await click(page, '#box3d-mode', { settle: 600 });
            const spot = { x: stage.x + stage.width * 0.46, y: stage.y + stage.height * 0.56 };
            await moveTo(page, spot.x, spot.y);
            await page.mouse.click(spot.x, spot.y);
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

    /** 3D scenes: a point cloud imported as it is, levelled for the eye, boxed by hand and fitted in the box views. */
    async scenes(page) {
        await signIn(page);
        await chapter(page, 'Chapter 5b', '3D scenes',
                      'Point clouds and meshes, boxed in their own coordinates');

        await say(page, 'A <b>3D Scene</b> project takes scans as they are: PLY, PCD, LAS, OBJ, glTF, STL.', 2600);
        await Promise.all([page.waitForURL(/\/projects\/new$/),
                           click(page, '#new-project-btn', { settle: 200 })]);
        await dressStage(page, { title: 'VisioFirm' });
        await say(page, 'In the list on the left: <b>Point clouds &amp; meshes</b>.', 1200);
        await clickZoomed(page, '.np-row[data-type="3D Scene"]', { scale: 1.3, settle: 900 });
        await say(page, 'The preview says what it reads and exports. Then <b>Set up your project</b>.', 2200);
        await spotlight(page, '#task-hero');
        await wait(page, 1000);
        await spotlight(page, null);
        await page.fill('#project-name', '');
        await type(page, '#project-name', 'Showroom');
        await type(page, '#class-names', 'crate, barrel, table');
        await say(page, 'A scan from a depth camera: six hundred thousand coloured points.', 2200);
        await page.setInputFiles('#create-zone input[data-files]', [manifest.scene_file]);
        await page.locator('#create-zone [data-label]', { hasText: /ready to import/ })
                  .waitFor({ timeout: 180000 }).catch(() => {});
        await Promise.all([page.waitForNavigation({ timeout: 120000 }),
                           click(page, '#create-btn', { settle: 200 })]);
        await page.waitForLoadState('networkidle');

        await page.goto(`${BASE}/annotation/Showroom`, { waitUntil: 'networkidle' });
        await dressStage(page, { title: 'VisioFirm' });
        await say(page, 'Converted once on the server; the preview streams in first, then the rest.', 1200);
        await page.locator('#image-grid .vb-cell').first().click();
        await page.waitForFunction(() => document.getElementById('view3d-stage')?.dataset.scene, null,
                                   { timeout: 180000 }).catch(() => {});
        await wait(page, 1600);
        await say(page, 'Tipped in its file, it is seen <b>level</b>: the view stands on its floor.', 2600);
        await spotlight(page, '#scene-info');
        await wait(page, 1300);
        await spotlight(page, null);
        await say(page, 'The file\'s own X, Y and Z stay as they are, shown in the corner.', 2400);
        const stage = await page.locator('#view3d-stage > canvas').boundingBox();
        await zoomTo(page, stage.x + 50, stage.y + 50, 1.8);
        await wait(page, 1400);
        await zoomOut(page);

        await say(page, 'The mouse is the camera\'s: drag to orbit, right-drag to pan, scroll to zoom.', 2400);
        await drag(page,
            { x: stage.x + stage.width * 0.45, y: stage.y + stage.height * 0.6 },
            { x: stage.x + stage.width * 0.3, y: stage.y + stage.height * 0.55 }, { steps: 30 });
        await wait(page, 900);
        await page.keyboard.press('Space');
        await wait(page, 1200);

        // Nearer: three presses of the zoom button, each a tenth closer.
        for (let i = 0; i < 3; i++) await click(page, '#zoom-in-btn', { settle: 250 });
        await wait(page, 900);

        // Where a point of the scan is on screen: the camera the viewer frames
        // the scene with, brought nearer by the three presses.
        const onScreen = (point) => page.evaluate(async ([at, rect]) => {
            const three = await import('/static/js/jslib/three/three.module.js');
            const name = document.getElementById('view3d-stage').dataset.scene;
            const info = await (await fetch(`/api/v1/projects/Showroom/scenes/${name}`)).json();
            const [low, high, r] = [info.bounds_min, info.bounds_max, info.rotation];
            const up = new three.Vector3(-r[3], -r[4], -r[5]);
            const forward = new three.Vector3(r[6], r[7], r[8]);
            const centre = new three.Vector3((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, (low[2] + high[2]) / 2);
            const size = Math.hypot(high[0] - low[0], high[1] - low[1], high[2] - low[2]);
            const camera = new three.PerspectiveCamera(60, rect.width / rect.height, size / 2000, size * 20);
            camera.up.copy(up);
            camera.position.copy(centre).addScaledVector(up, size * 0.45).addScaledVector(forward, -size * 0.75)
                .sub(centre).multiplyScalar(1 / 1.1 ** 3).add(centre);
            camera.lookAt(centre);
            camera.updateMatrixWorld();
            const s = new three.Vector3(...at).project(camera);
            return { x: rect.x + (s.x + 1) / 2 * rect.width, y: rect.y + (1 - s.y) / 2 * rect.height };
        }, [point, stage]);
        const boxCentre = (index) => page.evaluate(async (i) => {
            const box = (await import('/static/js/globals.js')).annotations[i].box3d;
            return [box.cx, box.cy, box.cz];
        }, index);
        const [crateA, crateB] = manifest.scene_objects.crate;

        await chooseClass(page, 'crate');
        await say(page, 'The <b>3D box</b> tool opens a flyout: <b>Add a shape</b>.', 2200);
        await clickZoomed(page, '#box3d-mode', { scale: 1.5, settle: 900 });
        await click(page, '#box3d-add', { settle: 600 });
        await say(page, 'The box rides on whatever is under the pointer; a click puts it down.', 1200);
        const first = await onScreen(crateA);
        await moveTo(page, first.x - 160, first.y + 60);
        await moveTo(page, first.x - 60, first.y + 20);
        await moveTo(page, first.x, first.y);
        await wait(page, 900);
        await page.mouse.click(first.x, first.y);
        await wait(page, 1200);
        await say(page, 'Again, on the second crate: as many boxes as there are objects.', 1200);
        await click(page, '#box3d-mode', { settle: 600 });
        await click(page, '#box3d-add', { settle: 600 });
        const second = await onScreen(crateB);
        await moveTo(page, second.x, second.y);
        await wait(page, 900);
        await page.mouse.click(second.x, second.y);
        await wait(page, 1400);

        await say(page, 'A click on a box selects it.', 1800);
        const firstBox = await onScreen(await boxCentre(0));
        await moveTo(page, firstBox.x, firstBox.y);
        await page.mouse.click(firstBox.x, firstBox.y);
        await wait(page, 1400);

        await say(page, 'Top, side and front show it square-on, with an oriented box\'s handles.', 2600);
        await spotlight(page, '.box-views');
        await wait(page, 1200);
        await spotlight(page, null);
        const field = async (id) => Number(await page.inputValue(id));
        const [length, height] = [await field('#box3d-length'), await field('#box3d-height')];
        const side = await page.locator('#box-view-side').boundingBox();
        const sideScale = Math.max(length / side.width, height / side.height) * 1.6;
        const bottom = { x: side.x + side.width / 2, y: side.y + side.height / 2 + height / 2 / sideScale };
        await zoomTo(page, side.x + side.width / 2, side.y + side.height / 2, 1.6);
        await wait(page, 700);
        await zoomOut(page);
        await say(page, 'It sat on the crate\'s lid. Drag the bottom <b>red</b> handle down to the floor.', 1200);
        await drag(page, bottom, { x: bottom.x, y: bottom.y + 0.55 / sideScale }, { steps: 28 });
        await wait(page, 900);
        await say(page, '<b>Fit to points</b> then tightens it onto what it holds.', 1600);
        await clickZoomed(page, '#box3d-fit', { scale: 1.4, settle: 1400 });

        const top = await page.locator('#box-view-top').boundingBox();
        const [topLength, topWidth] = [await field('#box3d-length'), await field('#box3d-width')];
        const topScale = Math.max(topWidth / top.width, topLength / top.height) * 1.6;
        const rotate = { x: top.x + top.width / 2, y: top.y + top.height / 2 - topLength / 2 / topScale - 20 };
        await say(page, 'From the top, the <b>blue</b> button turns it about the vertical.', 1000);
        await drag(page, rotate, { x: rotate.x + 36, y: rotate.y + 10 }, { steps: 24 });
        await wait(page, 900);
        await say(page, 'The panel and the main view follow every drag; each is one undo step.', 2200);
        await spotlight(page, '#view3d-panel');
        await wait(page, 1200);
        await spotlight(page, null);

        await say(page, 'Export as KITTI 3D or nuScenes, with each box also in the file\'s own coordinates.', 1200);
        // The export button is on the scene browser's toolbar.
        await click(page, '#viewport-btn-annotation', { settle: 1200 });
        await click(page, '#export-btn', { settle: 900 });
        await clickZoomed(page, '.format-card[data-format="KITTI_3D"]', { scale: 1.4, settle: 800 });
        await click(page, '#next-export-button', { settle: 900 });
        await click(page, '#confirm-export', { settle: 2400 });
        await say(page, null);
        await wait(page, 900);
    },

    /** Video: the player, keyframes on the timeline, and the three ways to fill the frames between. */
    async video(page) {
        await signIn(page);
        await chapter(page, 'Chapter 6', 'Video and tracking',
                      'Box an object on two frames, let a tracker do the rest');

        // Not openProject: that waits for an image grid a video project does not have.
        await page.goto(`${BASE}/annotation/Traffic_Clip`, { waitUntil: 'networkidle' });
        await dressStage(page, { title: 'VisioFirm' });
        await page.waitForFunction(() => document.querySelector('#loading-overlay')?.hidden
            && document.querySelector('#frame-total')?.textContent !== '0', null, { timeout: 60000 });
        await say(page, 'A video opens in a player, with a timeline under it.', 2400);
        await spotlight(page, '.vv-transport').catch(() => {});
        await wait(page, 1600);
        await spotlight(page, null);

        await say(page, '<b>Space</b> plays and pauses. Boxes follow the frame on screen.', 1000);
        await click(page, '#play-pause', { settle: 2600 });
        await click(page, '#play-pause', { settle: 900 });

        // The red car ahead, measured on cocosample/video.mp4 in video pixels.
        const CAR = { 100: [329, 217, 36, 33], 160: [316, 214, 56, 51] };
        const goTo = async (frame) => {
            await type(page, '#frame-input', String(frame), { delay: 80 });
            await page.press('#frame-input', 'Enter');
            await wait(page, 900);
        };
        const onScreen = (x, y) => page.evaluate(async ([x, y]) => {
            const { globals } = await import('/static/js/video_globals.js');
            const rect = globals.canvas.getBoundingClientRect();
            const view = globals.viewport;
            return { x: rect.left + view.x + x * view.zoom, y: rect.top + view.y + y * view.zoom };
        }, [x, y]);
        const boxCar = async (frame) => {
            const [x, y, w, h] = CAR[frame];
            await drag(page, await onScreen(x, y), await onScreen(x + w, y + h));
            await wait(page, 700);
        };

        await say(page, 'Type a frame number, or step with the arrow keys.', 600);
        await goTo(100);
        const car = page.locator('.classes-bottom .class-tag[data-class="car"] .class-tag-label');
        await click(page, car, { settle: 400 });
        await say(page, 'Box the car. A frame you annotate becomes a <b>keyframe</b>.', 400);
        await boxCar(100);
        await page.keyboard.press('i');
        await goTo(160);
        await boxCar(160);
        await page.keyboard.press('o');
        await say(page, 'Keyframes are the diamonds; <b>I</b> and <b>O</b> marked the range between them.', 2000);
        await spotlight(page, '.timeline-frames').catch(() => {});
        await wait(page, 1600);
        await spotlight(page, null);

        await say(page, '<b>Shift</b> + arrows jump from keyframe to keyframe.', 600);
        for (const key of ['Shift+ArrowLeft', 'Shift+ArrowRight']) {
            await page.keyboard.press(key);
            await wait(page, 1300);
        }

        const track = async (method, caption) => {
            await click(page, '#vf-tracker-btn', { settle: 900 });
            await click(page, `.method-option[data-method="${method}"]`, { settle: 700 });
            await say(page, caption, 600);
            await click(page, '#start-tracking', { settle: 600 });
            await page.waitForFunction(() => !document.querySelector('#tracker-modal')?.classList.contains('is-open'),
                null, { timeout: 300000 });
            await wait(page, 900);
            for (const frame of [115, 130, 145]) await goTo(frame);
        };
        await track('interpolate', '<b>Interpolate</b> draws straight-line boxes between the keyframes.');
        await say(page, 'Dashed boxes are proposals, named after what made them.', 2000);
        await track('cv2', 'An <b>OpenCV tracker</b> follows the pixels, and keyframes pull it back on course.');
        await track('sam2', '<b>SAM 2.1</b> follows the object by its mask: slower, most robust.');
        await say(page, 'When they look right, <b>Accept tracked</b> keeps them as annotations.', 1200);
        await spotlight(page, '#accept-btn').catch(() => {});
        await wait(page, 1600);
        await spotlight(page, null);
        await say(page, null);
        await wait(page, 900);
    },

    /** Display preferences: how the editor draws, for one person, applied as they change. */
    async display(page) {
        await signIn(page);
        await chapter(page, 'Chapter 7', 'Display preferences',
                      'How the editor draws shapes, for you alone');

        // Fresh proposals on an image that is already annotated, off camera,
        // so both kinds of shape are on screen to restyle.
        const subject = manifest.street[1];
        const job = await (await page.request.post(`${BASE}/api/v1/projects/${FOLDER}/predictions`, {
            data: { mode: 'custom-model', model: 'rtdetr-v2-r18', device: 'cuda', box_threshold: 0.3,
                    images: [subject] },
        })).json();
        await page.request.get(`${BASE}/api/v1/jobs/${job.id}?wait=120`, { timeout: 130000 }).catch(() => {});
        await openProject(page, FOLDER);
        await openImage(page, subject);
        await showAllPredictions(page);
        await say(page, 'Solid shapes are annotations; dashed ones are predictions waiting for review.', 2800);
        await wait(page, 600);

        await say(page, 'The <b>Display</b> menu changes how they are drawn, never the data.', 2400);
        await clickZoomed(page, '#display-toggle', { scale: 1.4, settle: 900 });
        await spotlight(page, '#display-panel');
        await wait(page, 1200);
        await spotlight(page, null);

        await say(page, 'Fade your annotations to see the image under them…', 2000);
        await slide(page, '#display-panel input[data-pref="annotation_opacity"]', 0.25);
        await wait(page, 900);
        await say(page, '…or draw them thicker.', 1600);
        await slide(page, '#display-panel input[data-pref="annotation_thickness"]', 0.55);
        await wait(page, 900);

        await say(page, 'Predictions can be dashed, dotted or solid.', 2000);
        for (const outline of ['dotted', 'solid', 'dashed']) {
            await click(page, `#display-panel [data-pref="prediction_outline"] button[data-value="${outline}"]`,
                        { settle: 1200 });
        }
        await say(page, 'And labels can carry each prediction\'s confidence.', 2200);
        const confidence = page.locator('#display-panel input[data-pref="show_confidence"]');
        const toggle = await confidence.locator('xpath=..').boundingBox();
        if (toggle) await moveTo(page, toggle.x + toggle.width / 2, toggle.y + toggle.height / 2);
        await confidence.evaluate((input) => input.click());
        await wait(page, 1600);
        await page.keyboard.press('Escape');
        await say(page, 'Each change applies at once, and is saved to your account.', 2400);
        await wait(page, 600);

        await say(page, 'The settings page has the rest, and follows you to every device.', 2600);
        await click(page, '.menu-icon', { settle: 700 });
        await click(page, 'a.settings', { settle: 1500 });
        await dressStage(page, { title: 'VisioFirm' });
        await wait(page, 600);
        await spotlight(page, '.vf-settings-nav');
        await wait(page, 1600);
        await spotlight(page, null);
        await page.mouse.wheel(0, 500);
        await wait(page, 1400);
        await page.mouse.wheel(0, -500);
        await wait(page, 800);
        await say(page, '<b>Reset to defaults</b> undoes it all.', 1800);
        await clickZoomed(page, '#preferences-reset', { scale: 1.4, settle: 1500 });
        await say(page, null);
        await wait(page, 800);
    },

    /** A project's own settings, and the Danger zone on a project made to be thrown away. */
    async project(page) {
        page.on('dialog', (d) => d.accept());
        await signIn(page);
        await chapter(page, 'Chapter 8', 'Project settings',
                      'General, classes, layout, and the Danger zone');

        await say(page, 'Every project has its own settings, behind the gear on its card.', 2400);
        await spotlight(page, `.project-card[data-project="${PILOT}"]`);
        await wait(page, 900);
        await spotlight(page, null);
        await click(page, `.project-card[data-project="${PILOT}"] .project-settings`, { settle: 1400 });
        await dressStage(page, { title: 'VisioFirm' });
        await wait(page, 600);

        await say(page, 'The name and description, and a labelling guide annotators and agents both read.', 2800);
        await type(page, '#general-form textarea[name="labeling_guide"]',
                   'car: any passenger car, van or taxi. Skip cars under 20 px.', { delay: 30 });
        await click(page, '#general-form button[type="submit"]', { settle: 1200 });

        await say(page, 'Classes: add, rename, reorder, delete. Every annotation follows.', 2600);
        await page.locator('#classes').scrollIntoViewIfNeeded();
        await wait(page, 500);
        await type(page, '#class-add input', 'truck', { delay: 70 });
        await click(page, '#class-add button', { settle: 900 });
        await click(page, '#class-list li[data-class="truck"] button[aria-label="Move truck up"]', { settle: 900 });
        const person = '#class-list li[data-class="person"] input';
        await click(page, person, { settle: 300 });
        await page.fill(person, '');
        await type(page, person, 'pedestrian', { delay: 70 });
        await page.press(person, 'Enter');
        await wait(page, 1200);

        await say(page, 'The annotation layout: each class\'s colour and line width, for everyone.', 2600);
        await page.locator('#layout').scrollIntoViewIfNeeded();
        await wait(page, 600);
        await spotlight(page, '#layout-classes');
        await wait(page, 1000);
        await spotlight(page, null);
        await page.locator('#layout-classes tr[data-class="car"] input[type="color"]').fill('#f97316');
        await wait(page, 700);
        const width = '#layout-classes tr[data-class="car"] input[aria-label="car line width"]';
        await click(page, width, { settle: 200 });
        await page.fill(width, '4');
        await page.dispatchEvent(width, 'change');
        await click(page, '#layout-save', { settle: 1400 });

        await say(page, 'And the <b>Danger zone</b>, at the bottom.', 1800);
        await page.locator('#danger').scrollIntoViewIfNeeded();
        await wait(page, 700);
        await spotlight(page, '#danger');
        await wait(page, 1800);
        await spotlight(page, null);

        const danger = async (action, caption, typed) => {
            if (caption) await say(page, caption);
            await page.locator('#danger').scrollIntoViewIfNeeded();
            await click(page, `.vf-danger [data-action="${action}"]`, { settle: 900 });
            await page.locator('#danger-dialog[open]').waitFor();
            await wait(page, 1200);
            if (typed) await type(page, '#danger-dialog input[name="confirm_name"]', typed, { delay: 60 });
            await Promise.all([page.waitForNavigation(), click(page, '#danger-confirm', { settle: 200 })]);
            await page.waitForLoadState('networkidle');
            await dressStage(page, { title: 'VisioFirm' });
            await wait(page, 900);
        };
        await danger('visibility', 'Make it private: only its creator and the organisation\'s owners see it.');
        await page.locator('#danger').scrollIntoViewIfNeeded();
        await spotlight(page, '#visibility-text');
        await wait(page, 1600);
        await spotlight(page, null);

        await danger('archive', 'Archive it: read-only, off the dashboard, nothing deleted.');
        await spotlight(page, '.vf-archived-banner');
        await wait(page, 1400);
        await spotlight(page, null);
        await page.goto(`${BASE}/dashboard/`, { waitUntil: 'networkidle' });
        await dressStage(page, { title: 'VisioFirm' });
        await say(page, 'It waits under <b>Archived</b>.', 1600);
        await click(page, '.dashboard-tabs a[href="/dashboard/?archived=1"]', { settle: 1500 });
        await dressStage(page, { title: 'VisioFirm' });
        await spotlight(page, `.project-card[data-project="${PILOT}"]`);
        await wait(page, 1500);
        await spotlight(page, null);
        await click(page, `.project-card[data-project="${PILOT}"] .project-settings`, { settle: 1400 });
        await dressStage(page, { title: 'VisioFirm' });
        await danger('unarchive', 'Unarchive brings it back, as it was.');

        await say(page, 'Transfer moves it to another organisation, or to someone\'s workspace.');
        await page.locator('#danger').scrollIntoViewIfNeeded();
        await click(page, '.vf-danger [data-action="transfer"]', { settle: 900 });
        await page.locator('#danger-dialog[open]').waitFor();
        await page.locator('#danger-dialog select[name="target"]').waitFor();
        await wait(page, 1400);
        await spotlight(page, '#danger-dialog');
        await wait(page, 1800);
        await spotlight(page, null);
        await click(page, '#danger-cancel', { settle: 800 });

        await danger('delete', 'Deleting asks for the project\'s name, and cannot be undone.', PILOT);
        await say(page, 'Gone, for everyone.', 1600);
        await say(page, null);
        await wait(page, 800);
    },

    /**
     * Account security: a passkey, two-step sign-in with an authenticator app
     * and recovery codes, sessions, and a scoped access token. Passkeys need a
     * name rather than an IP address, so this chapter runs on localhost, with
     * Chrome's virtual authenticator standing in for the fingerprint reader.
     */
    async security(page) {
        page.on('dialog', (d) => d.accept());
        const base = BASE.replace('127.0.0.1', 'localhost');
        const cdp = await page.context().newCDPSession(page);
        await cdp.send('WebAuthn.enable');
        await cdp.send('WebAuthn.addVirtualAuthenticator', {
            options: { protocol: 'ctap2', transport: 'internal', hasResidentKey: true,
                       hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true },
        });
        await signIn(page, base);
        await chapter(page, 'Chapter 9', 'Account security',
                      'Passkeys, two-step sign-in, sessions and access tokens');

        await say(page, 'Everything about signing in lives under <b>Security</b>.', 2200);
        await click(page, '.menu-icon', { settle: 700 });
        await click(page, 'a.security-settings', { settle: 1500 });
        await dressStage(page, { title: 'VisioFirm' });
        await wait(page, 600);

        await say(page, 'A passkey signs you in with a fingerprint, face or device PIN.', 2400);
        await page.locator('#passkeys-title').scrollIntoViewIfNeeded();
        await type(page, '#passkey-form input[name="name"]', 'This laptop', { delay: 60 });
        await click(page, '#passkey-form button[type="submit"]', { settle: 600 });
        await page.locator('#passkeys-list .vf-row', { hasText: 'This laptop' }).waitFor({ timeout: 20000 });
        await spotlight(page, '#passkeys-list');
        await wait(page, 1600);
        await spotlight(page, null);

        await say(page, 'Sign out, and back in with the passkey alone: no password.', 2400);
        await page.goto(`${base}/auth/logout`, { waitUntil: 'networkidle' });
        await page.goto(`${base}/auth/login`, { waitUntil: 'networkidle' });
        await dressStage(page, { title: 'VisioFirm' });
        await wait(page, 600);
        await Promise.all([page.waitForURL(/dashboard/), clickZoomed(page, '#passkey-sign-in', { scale: 1.4, settle: 300 })]);
        await page.waitForLoadState('networkidle');
        await dressStage(page, { title: 'VisioFirm' });
        await wait(page, 1400);

        await page.goto(`${base}/settings/security`, { waitUntil: 'networkidle' });
        await dressStage(page, { title: 'VisioFirm' });
        await say(page, 'Two-step sign-in asks for a code from an authenticator app after the password.', 2800);
        await page.locator('#twofactor-title').scrollIntoViewIfNeeded();
        await click(page, page.locator('#twofactor button', { hasText: 'Set up' }), { settle: 1200 });
        const secret = await page.locator('[data-testid="totp-secret"]').innerText();
        await spotlight(page, '#twofactor');
        await say(page, 'Scan the code with the app, then type the six digits it shows.', 2600);
        await spotlight(page, null);
        await type(page, '#twofactor input[name="code"]', totp(secret), { delay: 120 });
        await click(page, '#twofactor button[type="submit"]', { settle: 1200 });
        await page.locator('[data-testid="recovery-codes"] span').first().waitFor({ timeout: 20000 });
        await page.locator('[data-testid="recovery-codes"]').scrollIntoViewIfNeeded();
        await say(page, 'Ten recovery codes, shown once: each one works a single time if the phone is lost.', 3000);
        await spotlight(page, '[data-testid="recovery-codes"]');
        await wait(page, 2400);
        await spotlight(page, null);

        await say(page, 'Now a password alone is not enough.', 1800);
        await page.goto(`${base}/auth/logout`, { waitUntil: 'networkidle' });
        await page.goto(`${base}/auth/login`, { waitUntil: 'networkidle' });
        await dressStage(page, { title: 'VisioFirm' });
        await type(page, 'input[name="identifier"]', USER, { delay: 50 });
        await type(page, 'input[name="password"]', PASS, { delay: 40 });
        await Promise.all([page.waitForURL(/auth\/2fa/), click(page, 'button[type="submit"]', { settle: 300 })]);
        await dressStage(page, { title: 'VisioFirm' });
        await wait(page, 900);
        // The code that turned it on cannot be replayed: the next one is accepted.
        await type(page, 'input[name="code"]', totp(secret, 1), { delay: 120 });
        await Promise.all([page.waitForURL(/dashboard/), click(page, 'button[type="submit"]', { settle: 300 })]);
        await page.waitForLoadState('networkidle');
        await dressStage(page, { title: 'VisioFirm' });
        await wait(page, 1200);

        await page.goto(`${base}/settings/security`, { waitUntil: 'networkidle' });
        await dressStage(page, { title: 'VisioFirm' });
        await say(page, 'Every browser signed in is listed, with how it signed in.', 2400);
        await page.locator('#sessions-title').scrollIntoViewIfNeeded();
        await spotlight(page, '#sessions-list');
        await wait(page, 2200);
        await spotlight(page, null);
        await say(page, 'Sign out one, or everywhere else at once.', 1800);
        await click(page, '#sign-out-others', { settle: 1500 });

        await say(page, 'Scripts and agents use tokens: narrowed to some projects, read-only, expiring.', 2800);
        await page.locator('#tokens-title').scrollIntoViewIfNeeded();
        await type(page, '#token-form input[name="name"]', 'Nightly export', { delay: 50 });
        await page.selectOption('#token-form select[name="access"]', 'read');
        await wait(page, 500);
        await page.selectOption('#token-form select[name="scope"]', 'some');
        await wait(page, 600);
        await click(page, page.locator('#token-projects label', { hasText: /City.Survey/ }).locator('input'),
                    { settle: 600 });
        await click(page, '#token-form button[type="submit"]', { settle: 1000 });
        await page.locator('#token-created input').waitFor({ timeout: 20000 });
        await say(page, 'The token is shown once. Revoke it here, alone, at any time.', 2600);
        await spotlight(page, '#tokens');
        await wait(page, 2200);
        await spotlight(page, null);

        await say(page, 'Turning two-step off asks for the password again.', 2000);
        await page.locator('#twofactor-title').scrollIntoViewIfNeeded();
        await click(page, page.locator('#twofactor button', { hasText: 'Turn off' }), { settle: 800 });
        await type(page, '#password-dialog input[name="password"]', PASS, { delay: 40 });
        await click(page, '#password-dialog button[value="ok"]', { settle: 1500 });
        await say(page, null);
        await wait(page, 800);
    },

    /**
     * The assistant: connect a model in Settings, then ask it to label from the
     * editor. A real model (VF_LLM_MODEL through VF_LLM_URL, Ollama by default),
     * not a script, so what it says and how long it takes are what a user gets.
     */
    async assistant(page) {
        page.on('dialog', (d) => d.accept());   // the undo confirmation
        await signIn(page);
        await chapter(page, 'Chapter 10', 'The assistant',
                      'Ask a model to label, without leaving VisioFirm');

        await say(page, 'The assistant stays out of sight until you connect a model.', 2400);
        await connectModel(page);

        await openProject(page, FOLDER);
        const subject = manifest.street
            .map((name) => ({ name, cars: targetsFor(name).filter((t) => t.label === 'car').length }))
            .sort((a, b) => b.cars - a.cars)[0];
        await openImage(page, subject.name);
        await say(page, 'Now the <b>Assistant</b> button is on every page, scoped to this project.', 2600);
        await clickZoomed(page, '.vf-assistant-launcher', { scale: 1.4, settle: 1400 });

        const send = (text) => sendToAssistant(page, text, { delay: 28, settle: 800 });

        await say(page, 'Ask in plain words.', 1400);
        await send(`On ${subject.name}, detect the cars and save them as predictions. ` +
                   'Then look at the image with the predictions drawn and tell me, in two short sentences, what you see.');
        await say(page, 'It calls VisioFirm\'s tools, and you watch each call as it happens.', 2600);
        await settled(page, 240000);
        await say(page, null);
        await wait(page, 800);
        await spotlight(page, '.vf-assistant-log');
        await wait(page, 3500);
        await spotlight(page, null);

        await showAllPredictions(page);
        await say(page, 'Its work lands as <b>predictions</b>, waiting for a person to accept.', 2600);
        await reloadImage(page);
        await wait(page, 2400);

        await say(page, 'Anything destructive waits for you, with a preview of what it would do.', 2800);
        await send(`Discard the predictions on ${subject.name}.`);
        await page.locator('.vf-approval').last().waitFor({ timeout: 180000 }).catch(() => {});
        await wait(page, 900);
        await spotlight(page, page.locator('.vf-approval').last());
        await wait(page, 2400);
        await spotlight(page, null);
        await click(page, page.locator('.vf-approval button', { hasText: 'Reject' }).last(), { settle: 900 });
        await say(page, 'Rejected: the model is told, and nothing is deleted.', 2200);
        await settled(page, 180000);
        await wait(page, 1500);

        await say(page, 'And <b>Undo</b> takes back everything this conversation changed.', 2600);
        await clickZoomed(page, '.vf-assistant-head button[title^="Undo"]', { scale: 1.5, settle: 1500 });
        await page.locator('.vf-msg-note', { hasText: 'Restored' }).waitFor({ timeout: 20000 }).catch(() => {});
        await scrollLogToEnd(page);
        await spotlight(page, page.locator('.vf-msg-note', { hasText: 'Restored' }).last()).catch(() => {});
        await wait(page, 1600);
        await spotlight(page, null);
        await reloadImage(page);
        await wait(page, 2200);
        await say(page, null);
        await wait(page, 800);
    },

    /**
     * MCP: turn it on, let VisioFirm register the server with an agent, then
     * watch that agent (Claude Code, on its own subscription) label the project.
     * VISIOFIRM_MCP_HOME on the server keeps the registration out of the real
     * home directory; the agent run itself is started from here.
     */
    async mcp(page) {
        await signIn(page);
        await chapter(page, 'Chapter 11', 'Your own agent, over MCP',
                      'Claude Code, Codex, Grok, opencode and others, on their own subscriptions');

        await click(page, '.menu-icon', { settle: 700 });
        await click(page, 'a.assistant-settings', { settle: 1500 });
        await dressStage(page, { title: 'VisioFirm' });
        await wait(page, 600);
        await say(page, 'Agents that bring their own model connect over <b>MCP</b>.', 2400);
        await page.locator('#mcp-title').scrollIntoViewIfNeeded();
        await wait(page, 600);
        await clickZoomed(page, 'label.vf-switch:has(#mcp-toggle)', { scale: 1.5, settle: 1500 });
        await page.locator('#mcp-body .vf-client').first().waitFor({ timeout: 30000 });
        await say(page, 'VisioFirm offers to set it up, and finds the agents on this machine.', 2600);
        await spotlight(page, '#mcp-body');
        await wait(page, 2400);
        await spotlight(page, null);

        await say(page, 'One click registers it, with its own token you can revoke alone.', 2600);
        const claude = page.locator('.vf-client', { hasText: 'Claude Code' });
        await claude.scrollIntoViewIfNeeded();
        await click(page, claude.locator('button', { hasText: 'Connect' }), { settle: 800 });
        await page.locator('#mcp-feedback .vf-flash').waitFor({ timeout: 60000 }).catch(() => {});
        await wait(page, 1200);
        await spotlight(page, '#mcp-feedback');
        await wait(page, 2000);
        await spotlight(page, null);

        await say(page, 'Elsewhere, the same setup is a snippet to paste.', 2200);
        await click(page, page.locator('button', { hasText: 'Show configuration snippets' }), { settle: 1200 });
        const codex = page.locator('details', { hasText: 'Codex' }).first();
        if (await codex.count()) {
            await click(page, codex.locator('summary'), { settle: 1000 });
            await spotlight(page, codex);
            await wait(page, 2200);
            await spotlight(page, null);
        }

        // The agent itself, started with the registration VisioFirm just wrote.
        const subject = manifest.street.find((name) => targetsFor(name).some((t) => t.label === 'person'))
            ?? manifest.street[0];
        const job = startAgent(subject);
        await openProject(page, FOLDER);
        await openImage(page, subject);
        await say(page, 'Meanwhile, in a terminal, Claude Code is asked to label this image.', 2800);
        const deadline = Date.now() + 300000;
        while (Date.now() < deadline && job.exitCode === null) {
            const pending = await page.request
                .get(`${BASE}/api/v1/projects/${encodeURIComponent(PROJECT)}/images/${subject}/annotations`)
                .then((r) => r.json()).catch(() => null);
            if ((pending?.predictions ?? []).some((p) => (p.origin ?? '').startsWith('agent:'))) break;
            await wait(page, 2500);
        }
        await say(page, null);
        await page.goto(page.url(), { waitUntil: 'networkidle' });
        await dressStage(page, { title: 'VisioFirm' });
        await openImage(page, subject);
        await say(page, 'Its boxes arrive as predictions, credited to that agent, not to you.', 2800);
        await wait(page, 2400);

        await say(page, 'And one switch, under Administration, turns agents off for the whole install.', 2600);
        await page.goto(`${BASE}/settings/admin`, { waitUntil: 'networkidle' });
        await dressStage(page, { title: 'VisioFirm' });
        await spotlight(page, page.locator('section').filter({ has: page.locator('#agents-title') }));
        await wait(page, 2600);
        await spotlight(page, null);
        await say(page, null);
        await wait(page, 800);
        await new Promise((resolve) => (job.exitCode === null ? job.on('exit', resolve) : resolve()));
    },

    /**
     * A whole project from the grid: the assistant pre-annotates every image,
     * rejects one class across the project, then removes chosen boxes on one
     * image. Expects the unlabelled "City Survey" project and an endpoint
     * (left configured by the assistant chapter).
     */
    async grid(page) {
        await signIn(page);
        await chapter(page, 'Chapter 12', 'A whole project, from the grid',
                      'Pre-annotate everything, then tidy up, in plain words');
        await openProject(page, SURVEY);
        const count = (await (await page.request.get(`${BASE}/api/v1/projects/${SURVEY}/images`)).json()).length;
        await say(page, `${count} images, none labelled yet.`, 2200);
        await spotlight(page, '#image-grid');
        await wait(page, 1600);
        await spotlight(page, null);

        await clickZoomed(page, '.vf-assistant-launcher', { scale: 1.4, settle: 1200 });
        await click(page, '.vf-assistant-head button[title="New conversation"]', { settle: 700 });
        await say(page, 'Ask for the whole project at once.', 1600);
        await sendToAssistant(page,
            'Pre-annotate every unlabelled image in this project for all its classes. Wait for the job ' +
            'to finish, then tell me in one sentence how many predictions there are per class.');
        await say(page, 'It runs VisioFirm\'s detector over every image, as a background job, and waits for it.');
        await settled(page);
        await say(page, null);
        await wait(page, 800);
        await spotlight(page, page.locator('.vf-msg-assistant').last()).catch(() => {});
        await wait(page, 3000);
        await spotlight(page, null);

        await click(page, '.vf-assistant-head button[title="Close"]', { settle: 900 });
        await say(page, 'The browser follows along: they are all <b>To review</b> now.', 2600);
        await spotlight(page, '#status-filter');
        await wait(page, 2200);
        await spotlight(page, null);

        await click(page, '.vf-assistant-launcher', { settle: 1000 });
        await say(page, 'Reject a whole class, across the project.', 1800);
        await sendToAssistant(page, 'Reject all the person predictions in the project; keep the cars and buses.');
        await approve(page, 'It shows what would go, per class and image, before deleting anything.');
        await settled(page);
        await wait(page, 2000);

        const subject = await mostWith(page, SURVEY, 'car');
        await click(page, '.vf-assistant-head button[title="Close"]', { settle: 700 });
        await openImage(page, subject.name);
        await showAllPredictions(page);
        await say(page, `${subject.count} cars proposed here, and no people left.`, 2400);

        await click(page, '.vf-assistant-launcher', { settle: 1000 });
        await say(page, 'Or several chosen boxes on one image, in one step.', 2000);
        await sendToAssistant(page,
            `On ${subject.name}, delete the two car predictions with the lowest confidence, in one step. Leave the rest.`);
        await approve(page, 'Two boxes, one image, one approval.');
        await settled(page);
        await wait(page, 1200);
        await reloadImage(page);
        await say(page, 'Every change is part of this conversation, so <b>Undo</b> can take it all back.', 2800);
        await say(page, null);
        await wait(page, 800);
    },

    /**
     * Codex in a terminal, doing the grid chapter's work over MCP. The session itself
     * is captured beforehand as an asciicast (VF_CODEX_CAST, with its captions
     * in the matching .markers.json: [seconds, text] pairs) and replayed here
     * through xterm.js, so it is encoded and captioned like every other clip.
     */
    async codex(page) {
        const cast = process.env.VF_CODEX_CAST;
        if (!cast) throw new Error('codex chapter: set VF_CODEX_CAST to the recorded session');
        const markers = JSON.parse(readFileSync(cast.replace(/\.cast$/, '.markers.json'), 'utf8'));
        await page.goto(`file://${join(HERE, 'terminal.html')}`);
        await dressStage(page, { title: 'Codex' });
        // Nothing is clicked in a terminal: no pointer on screen.
        await page.addStyleTag({ content: '#vf-cursor, #vf-ripple { display: none !important; }' });
        await page.evaluate(([text]) => window.loadCast(text, 'codex — ~/city-survey'), [readFileSync(cast, 'utf8')]);
        await chapter(page, 'Chapter 13', 'Codex, in the terminal',
                      'The same work, from a coding agent over MCP');
        for (const [at, text] of markers) {
            await page.evaluate((t) => window.playUntil(t), at);
            await say(page, text);
        }
        // End on Codex's answer, a few seconds after the last caption, before
        // quitting it clears the screen.
        await page.evaluate((t) => window.playUntil(t), markers.at(-1)[0] + 4.5);
        await wait(page, 1500);
        await say(page, null);
        await wait(page, 600);
    },

    /**
     * A project run from the chat: a zip dropped on the panel becomes a project,
     * the model reads its class balance, adds a class, removes one (an approval),
     * restyles the editor, and deletes the project (another approval).
     */
    async chatProjects(page) {
        await signIn(page);
        await chapter(page, 'Chapter 14', 'A project, from the chat',
                      'Create it, ask about it, change it, delete it');
        await say(page, `First, connect a model: here <b>${LLM_MODEL}</b>, through Ollama.`, 2600);
        await connectModel(page);
        await page.goto(`${BASE}/dashboard/`, { waitUntil: 'networkidle' });
        await dressStage(page, { title: 'VisioFirm' });
        await openAssistant(page);

        await say(page, 'Drop images, a zip or a whole folder on the panel, or pick them here.', 2400);
        await spotlight(page, '.vf-assistant-actions');
        await wait(page, 1600);
        await spotlight(page, null);
        await dropOnPanel(page, manifest.chat_zip);
        await page.locator('.vf-assistant-panel', { hasText: '1 file attached' }).waitFor({ timeout: 120000 });
        await say(page, 'It uploads at once. The model gets the names and counts, never the files.', 2800);
        await ask(page, 'Create a Bounding Box project called "Street Cars" with the classes car, person, bus ' +
                        'and truck from these files. Just create it for now.',
                  'It calls <b>create_project</b> with the upload.');

        // The new card shows after a reload; the conversation is kept.
        await page.goto(`${BASE}/dashboard/`, { waitUntil: 'networkidle' });
        await dressStage(page, { title: 'VisioFirm' });
        await say(page, 'The project is there, with the labels its COCO file carried.', 2400);
        await spotlight(page, page.locator('.project-card', { hasText: 'Street Cars' }));
        await wait(page, 1800);
        await spotlight(page, null);

        await showAssistant(page);
        await ask(page, 'Is the Street Cars dataset balanced? What should I do about it?',
                  'It reads the <b>class balance</b>: counts, shares, sizes, what is short.', { hold: 1000 });
        await spotlight(page, page.locator('.vf-msg-assistant').last());
        await wait(page, 6000);
        await spotlight(page, null);

        await click(page, '.vf-assistant-head button[title="Close"]', { settle: 700 });
        await say(page, 'The same numbers are in the project\'s <b>Overview</b>.', 2200);
        const card = page.locator('.project-card', { hasText: 'Street Cars' });
        await click(page, card.locator('.menu-btn'), { settle: 500 });
        await click(page, card.locator('[data-action="overview"]'), { settle: 1500 });
        await page.locator('#class-balance .balance-table').waitFor({ timeout: 20000 });
        await page.locator('#class-balance').scrollIntoViewIfNeeded();
        await spotlight(page, '#class-balance');
        await wait(page, 4500);
        await spotlight(page, null);
        await click(page, '#overview-modal .close-btn', { settle: 700 });

        await showAssistant(page);
        await ask(page, 'Add the class bicycle to Street Cars.', 'Adding a class just happens.');
        await say(page, 'Removing one does not: it waits for you.', 1800);
        await askToApprove(page, 'Remove the class truck from Street Cars, with its annotations.',
                           'It says what would go, per class, before anything does.');
        await settled(page, 300000);
        await wait(page, 2500);

        await ask(page, 'In Street Cars, draw the cars in orange with a 40% fill, and every box with 3 px lines.',
                  'The <b>annotation layout</b>: colours, line width, fill.');
        const busy = await mostWith(page, 'Street_Cars', 'car', 'annotations');
        await openProject(page, 'Street_Cars');
        await openImage(page, busy.name);
        await say(page, 'The editor draws with it at once.', 2600);
        await wait(page, 1500);

        await showAssistant(page);
        await askToApprove(page, 'That was a test: delete the Street Cars project.',
                           'Deleting a project shows how many images and annotations go with it.');
        await settled(page, 300000);
        await wait(page, 2500);
        await page.goto(`${BASE}/dashboard/`, { waitUntil: 'networkidle' });
        await dressStage(page, { title: 'VisioFirm' });
        await say(page, 'Gone, and only because you approved it.', 2400);
        await say(page, null);
        await wait(page, 800);
    },

    /** The assistant on each image type: boxes, rotated boxes, outlines, and class labels. */
    async chatImages(page) {
        await signIn(page);
        await chapter(page, 'Chapter 15', 'Every image project, by asking',
                      'Boxes, rotated boxes, outlines and class labels');

        // A scene with a vehicle in it (seed.py lists those first).
        const street = manifest.survey[0];
        await openProject(page, SURVEY);
        await openImage(page, street);
        await openAssistant(page);
        await say(page, '<b>Bounding boxes</b>: the model runs VisioFirm\'s detector, then checks the result.', 2600);
        await ask(page, `Find the cars, buses and people on ${street} and save them as predictions. ` +
                        'A quick pass is fine.');
        await reloadImage(page);
        await showAllPredictions(page);
        await wait(page, 2400);

        await openProject(page, 'Harbour');
        const harbour = await openImage(page);
        await openAssistant(page);
        await say(page, '<b>Oriented boxes</b>: the same tools, turned to fit the object.', 2400);
        await ask(page, `On ${harbour}, find the boats and save them as rotated boxes for review. ` +
                        'A quick pass is fine.');
        await reloadImage(page);
        await showAllPredictions(page);
        await wait(page, 2400);

        const animal = biggestSubject(manifest.pets);
        await openProject(page, 'Animal_Shapes');
        await openImage(page, animal.name);
        await openAssistant(page);
        await say(page, '<b>Segmentation</b>: an outline from the segmenter, not drawn by the model.', 2600);
        await ask(page, `Segment the ${animal.target.label} on ${animal.name} and save its outline as a ` +
                        'prediction. A quick pass is fine.');
        await reloadImage(page);
        await showAllPredictions(page);
        await wait(page, 2400);

        await openProject(page, 'Animal_Photos');
        await openAssistant(page);
        await say(page, '<b>Classification</b>: one label per image, for the whole project.', 2400);
        await ask(page, 'Give every image in this project its class and save them for me to review. ' +
                        'A quick pass is fine.', null, { hold: 1000 });
        await spotlight(page, page.locator('.vf-msg-assistant').last());
        await wait(page, 4000);
        await spotlight(page, null);
        await click(page, '.vf-assistant-head button[title="Close"]', { settle: 700 });
        await openImage(page);
        await say(page, 'The proposed class is the one selected, waiting for a person to approve.', 2400);
        await spotlight(page, '#class-tags-container');
        await wait(page, 2400);
        await spotlight(page, null);
        await say(page, null);
        await wait(page, 800);
    },

    /** The assistant in 3D and video: a box in metres, and a car followed with SAM 2.1, as boxes and as masks. */
    async chatVideo(page) {
        await signIn(page);
        await chapter(page, 'Chapter 16', '3D and video, by asking',
                      'A box in metres; a car followed through a clip');

        // As in the 3D chapter: estimate depth before the camera gets there.
        const photo = manifest.depth[0];
        await page.request.post(`${BASE}/api/v1/projects/Street Depth/images/${photo}/depth`,
                                { data: {}, timeout: 600000 }).catch(() => {});
        await openProject(page, 'Street_Depth');
        await openImage(page, photo);
        await openAssistant(page);
        await say(page, '<b>3D</b>: a 2D box from the detector, stood up in metres from the depth map.', 2800);
        await ask(page, `On ${photo}, find the largest car and stand a 3D box in it, saved as a prediction. ` +
                        'A quick pass is fine.');
        await reloadImage(page);
        await click(page, '.vf-assistant-head button[title="Close"]', { settle: 700 });
        await page.waitForFunction(
            () => !document.querySelector('.view-switch-btn[data-view="3d"]')?.disabled,
            null, { timeout: 240000 },
        ).catch(() => {});
        await click(page, '.view-switch-btn[data-view="3d"]', { settle: 1500 });
        const stage = await page.locator('#view3d-stage > canvas').boundingBox().catch(() => null);
        if (stage) {
            await drag(page,
                { x: stage.x + stage.width * 0.52, y: stage.y + stage.height * 0.5 },
                { x: stage.x + stage.width * 0.36, y: stage.y + stage.height * 0.46 },
                { steps: 34 });
        }
        await say(page, 'Its box, in the point cloud.', 2400);
        await wait(page, 1200);

        const follow = async (folder, request, caption) => {
            await openVideo(page, folder);
            await goToFrame(page, 100);
            await openAssistant(page);
            await say(page, caption, 2600);
            await ask(page, request);
            // Keeping a keyframe replaces that frame's boxes, so the model asks first.
            while (await page.locator('.vf-approval:not(.approved):not(.rejected)').count()) {
                await approve(page, 'Saving a keyframe replaces that frame, so it asks first.');
                await settled(page, 600000);
                await scrollLogToEnd(page);
                await wait(page, 3000);
            }
            // Tracked frames are read when the editor opens.
            await openVideo(page, folder);
            for (const frame of [100, 115, 130, 145, 160]) await goToFrame(page, frame);
        };
        await follow('Traffic_Clip',
                     'In this video, find the red car just ahead at frame 100, keep it as a keyframe, ' +
                     'then track it to frame 160 with SAM 2.1. A quick pass is fine.',
                     '<b>Video</b>: find the car on one frame, keep it, let SAM 2.1 follow it.');
        await follow('Traffic_Masks',
                     'At frame 100, segment the red car just ahead as a mask and keep it as a keyframe, ' +
                     'then track the mask to frame 160 with SAM 2.1. A quick pass is fine.',
                     '<b>Video segmentation</b>: the same, as a mask on every frame.');
        await say(page, 'Every tracked frame is a proposal, to accept or correct.', 2600);
        await say(page, null);
        await wait(page, 800);
    },
};

// ------------------------------------------------------------- the agents

/** This script's folder, where terminal.html lives. */
const HERE = new URL('.', import.meta.url).pathname;

/** The panel has stopped working: answered, or waiting for an approval. */
function settled(page, timeout = 300000) {
    return page.waitForFunction(() => {
        const s = document.querySelector('.vf-assistant-status')?.textContent ?? '';
        return !s.startsWith('Working');
    }, null, { timeout, polling: 500 }).catch(() => {});
}

async function sendToAssistant(page, text, { delay = 22, settle = 2500 } = {}) {
    await type(page, '.vf-assistant-input', text, { delay });
    await click(page, '.vf-assistant-actions .vf-btn--primary', { settle });
}

function scrollLogToEnd(page) {
    return page.evaluate(() => {
        const log = document.querySelector('.vf-assistant-log');
        if (log) log.scrollTop = log.scrollHeight;
    });
}

/** Show the pending approval, then approve it. */
async function approve(page, caption) {
    const card = page.locator('.vf-approval:not(.approved):not(.rejected)').last();
    await card.waitFor({ timeout: 300000 });
    await scrollLogToEnd(page);
    await say(page, caption);
    await wait(page, 600);
    await spotlight(page, card);
    await wait(page, 3200);
    await spotlight(page, null);
    await click(page, card.locator('button', { hasText: 'Approve' }), { settle: 2500 });
}

/** The image of a project with the most of one class, among its `predictions` or `annotations`. */
async function mostWith(page, folder, label, field = 'predictions') {
    const api = `${BASE}/api/v1/projects/${folder}`;
    let best = null;
    for (const image of await (await page.request.get(`${api}/images`)).json()) {
        const found = await (await page.request.get(`${api}/images/${image.filename}/annotations`)).json();
        const count = found[field].filter((p) => p.label === label).length;
        if (!best || count > best.count) best = { name: image.filename, count };
    }
    return best;
}

/** Settings > Assistant & MCP: add the endpoint, which sends it a test message. */
async function connectModel(page) {
    await click(page, '.menu-icon', { settle: 700 });
    await click(page, 'a.assistant-settings', { settle: 1500 });
    await dressStage(page, { title: 'VisioFirm' });
    await wait(page, 600);

    await say(page, 'Any <b>OpenAI-compatible</b> endpoint: Ollama, LM Studio, vLLM, an API key.', 2600);
    await spotlight(page, '#chat-title');
    await wait(page, 900);
    await spotlight(page, null);
    await page.selectOption('#provider-preset', '0');
    await wait(page, 700);
    await page.fill('#provider-form input[name="base_url"]', '');
    await type(page, '#provider-form input[name="base_url"]', LLM_URL, { delay: 25 });
    await page.fill('#provider-form input[name="model"]', '');
    await type(page, '#provider-form input[name="model"]', LLM_MODEL, { delay: 45 });
    await say(page, 'Adding it sends a test message, so you know it answers.', 2200);
    await clickZoomed(page, '#provider-form button[type="submit"]', { scale: 1.35, settle: 600 });
    await page.locator('#providers-feedback .vf-flash').waitFor({ timeout: 90000 });
    await wait(page, 1200);
    await spotlight(page, '#providers-feedback');
    await wait(page, 2000);
    await spotlight(page, null);
}

/** Accept the editor's offer to reload an image the assistant changed. */
async function reloadImage(page) {
    const reload = page.locator('.vf-assistant-notice button', { hasText: 'Reload' });
    await reload.waitFor({ timeout: 8000 }).catch(() => {});
    if (await reload.count()) await click(page, reload, { settle: 1800 });
}

/**
 * Drop a file on the assistant panel as a file manager would: the panel's own
 * drop handler takes it, through the same upload as the import dialog.
 */
async function dropOnPanel(page, path) {
    const name = path.split('/').pop();
    const data = (await readFile(path)).toString('base64');
    const transfer = await page.evaluateHandle(([name, data]) => {
        const files = new DataTransfer();
        files.items.add(new File([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))], name));
        return files;
    }, [name, data]);
    const panel = page.locator('.vf-assistant-panel');
    await panel.dispatchEvent('dragover', { dataTransfer: transfer });
    await wait(page, 1600);
    await panel.dispatchEvent('drop', { dataTransfer: transfer });
}

/** Ask, wait for the whole answer (or an approval), and hold on it. */
async function ask(page, text, caption = null, { hold = 3500 } = {}) {
    await sendToAssistant(page, text, { delay: 16, settle: 1200 });
    if (caption) await say(page, caption);
    await settled(page, 600000);
    await say(page, null);
    await scrollLogToEnd(page);
    await wait(page, hold);
}

/**
 * Ask for something destructive and approve its card. A careful model may
 * preview first and ask in words; the go-ahead is then given as a user would.
 */
async function askToApprove(page, text, caption) {
    await ask(page, text, null, { hold: 2500 });
    if (!await page.locator('.vf-approval:not(.approved):not(.rejected)').count()) {
        await ask(page, 'Yes, go ahead.', null, { hold: 1500 });
    }
    await approve(page, caption);
}

/** Open the panel on the current conversation; it stays open across a reload. */
async function showAssistant(page) {
    if (await page.locator('.vf-assistant-launcher').isVisible()) {
        await click(page, '.vf-assistant-launcher', { settle: 1000 });
    }
}

/** Open the panel on a fresh conversation. */
async function openAssistant(page) {
    await showAssistant(page);
    await click(page, '.vf-assistant-head button[title="New conversation"]', { settle: 700 });
}

/** A video project's editor, once its first frame is up. */
async function openVideo(page, folder) {
    await page.goto(`${BASE}/annotation/${folder}`, { waitUntil: 'networkidle' });
    await dressStage(page, { title: 'VisioFirm' });
    await page.waitForFunction(() => document.querySelector('#loading-overlay')?.hidden
        && document.querySelector('#frame-total')?.textContent !== '0', null, { timeout: 60000 });
    await wait(page, 800);
}

/** Step the video editor to a frame. */
async function goToFrame(page, frame) {
    await type(page, '#frame-input', String(frame), { delay: 70 });
    await page.press('#frame-input', 'Enter');
    await wait(page, 1100);
}

const LLM_URL = process.env.VF_LLM_URL ?? 'http://localhost:11434/v1';
const LLM_MODEL = process.env.VF_LLM_MODEL ?? 'kimi-k2.7-code:cloud';

/**
 * Run Claude Code against the server, with the MCP entry the Connect button
 * wrote under VISIOFIRM_MCP_HOME. Only VisioFirm's tools are allowed.
 */
function startAgent(image) {
    const home = process.env.VF_MCP_HOME;
    if (!home) throw new Error('mcp chapter: set VF_MCP_HOME to the server\'s VISIOFIRM_MCP_HOME');
    const written = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'));
    const server = written.mcpServers?.visiofirm
        ?? Object.values(written.projects ?? {}).map((p) => p.mcpServers?.visiofirm).find(Boolean);
    if (!server) throw new Error('mcp chapter: Connect did not register visiofirm with Claude Code');
    const config = join(OUT, '.claude-mcp.json');
    writeFileSync(config, JSON.stringify({ mcpServers: { visiofirm: server } }));
    const prompt = `Use only the visiofirm tools. In project "${PROJECT}", run detect on ${image} ` +
        'with the prompt "person" and save the results as predictions. Then reply with one sentence.';
    const child = spawn('claude', ['-p', prompt, '--mcp-config', config, '--strict-mcp-config',
                                   '--allowedTools', 'mcp__visiofirm'],
                        { stdio: ['ignore', 'pipe', 'pipe'] });
    let out = '';
    child.stdout.on('data', (d) => { out += d; });
    child.stderr.on('data', (d) => { out += d; });
    child.on('exit', (code) => console.log(`  claude exited ${code}: ${out.trim().slice(0, 300)}`));
    return child;
}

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
