/**
 * The Semantic Segmentation editor in a real browser.
 *
 * A label map is painted with the brush, filled with the bucket, a polygon
 * or one SAM click, and erased; "Unpainted only" keeps what is labelled
 * already. Each stroke is one undo step and one draft save on release; redo
 * puts it back. Approve stores one mask per class, and a project exported as
 * label PNGs imports into another with the same pixels.
 *
 * Expects `tests/e2e/serve.py` running with its `Streets` project: two 640 x
 * 480 pictures, each a red disc centred at (190, 200), radius 110, and a blue
 * block from (360, 150) to (580, 380), on a plain ground. VF_SHOTS names a
 * folder for screenshots.
 */

import { eventually, launch, settled, visit } from './waits.mjs';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const PROJECT = 'Streets';
const SHOTS = process.env.VF_SHOTS;

let passed = 0;
let failed = 0;
const pageErrors = [];

function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(60)} ${detail}`);
    ok ? passed++ : failed++;
}

const browser = await launch();
const page = await (await browser.newContext({ viewport: { width: 1500, height: 950 } })).newPage();
page.on('pageerror', (e) => pageErrors.push(e.message));
page.on('dialog', (d) => d.accept());
const saves = [];
page.on('request', (r) => {
    if (r.method() === 'PUT' && /\/annotations$/.test(r.url())) saves.push(JSON.parse(r.postData() || '{}'));
});
const snap = async (name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };

await page.goto(`${BASE}/auth/login`);
await page.fill('input[name="identifier"]', 'pwuser');
await page.fill('input[name="password"]', 'pw-secret');
await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

const api = (path, init) => page.evaluate(async ([p, i]) => (await fetch(`/api/v1${p}`, i)).json(), [path, init]);
/** Labelled pixels per class on an image, from the server. */
const areas = async (image = 'street0.png', project = PROJECT) => {
    const page_ = await api(`/projects/${project}/images/${image}/annotations`);
    const out = {};
    for (const a of page_.annotations ?? []) {
        out[a.label] = (out[a.label] ?? 0) + a.mask.counts.filter((_, i) => i % 2).reduce((s, n) => s + n, 0);
    }
    return out;
};

/** Open street0.png in the editor, once its annotations are in. */
const openFirst = async () => {
    await page.locator('#image-grid .vb-cell[data-tip="street0.png"]').click();
    await eventually(() => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.url),
                     (key) => key?.endsWith('street0.png'));
    await settled(page);
};
// From a blank map, so the suite can run again on the same server.
await page.evaluate(async (project) => fetch(`/api/v1/projects/${project}/images/street0.png/annotations`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ annotations: [], draft: true }),
}), PROJECT);
await visit(page, `${BASE}/annotation/${PROJECT}`);
await openFirst();

/** Where an image pixel is on the page. */
const at = (x, y) => page.evaluate(async ([ix, iy]) => {
    const { viewport, canvas } = (await import('/dev/js/editor.js')).editor;
    const box = canvas.getBoundingClientRect();
    return { x: box.left + viewport.x + ix * viewport.zoom, y: box.top + viewport.y + iy * viewport.zoom };
}, [x, y]);
const drag = async (points) => {
    const first = await at(...points[0]);
    await page.mouse.move(first.x, first.y);
    await page.mouse.down();
    for (const point of points.slice(1)) {
        const p = await at(...point);
        await page.mouse.move(p.x, p.y, { steps: 6 });
    }
    await page.mouse.up();
};
const click = async (x, y) => {
    const p = await at(x, y);
    await page.mouse.click(p.x, p.y);
};
const pickClass = (name) => page.locator('#class-tags-container .class-tag-label', { hasText: name }).click();

// ------------------------------------------------------------ the tools
const shown = await page.$$eval('.canvas-controls .control-btn', (els) => els.map((e) => e.id));
step('brush, eraser, fill, polygon and one-click are offered',
     ['brush-mode', 'eraser-mode', 'fill-mode', 'polygon-mode', 'magic-mode'].every((id) => shown.includes(id)),
     shown.join(' '));
step('nothing to select, delete or duplicate on a label map',
     !['select-mode', 'delete-btn', 'duplicate-btn'].some((id) => shown.includes(id)));
step('the brush is in hand', await page.locator('#brush-mode.active').count() === 1);
step('the label map strip is shown', await page.isVisible('#mask-bar'));

// ------------------------------------------------------------ a stroke saves once
await pickClass('ground');
saves.length = 0;
await drag([[20, 440], [120, 440], [220, 440]]);
await settled(page);
step('one brush stroke is one save, a draft', saves.length === 1 && saves[0].draft === true,
     `${saves.length} saves`);
let found = await areas();
step('the stroke is stored as the active class\'s mask', found.ground > 3000 && Object.keys(found).length === 1,
     JSON.stringify(found));
const stroke = found.ground;

await page.keyboard.press('Control+z');
await settled(page);
found = await areas();
step('undo takes the stroke back, and saves that', !found.ground && saves.length === 2, JSON.stringify(found));
await page.keyboard.press('Control+y');
await settled(page);
found = await areas();
step('redo puts it back', found.ground === stroke, JSON.stringify(found));

// ------------------------------------------------------------ one click with SAM
await pickClass('disc');
await page.click('#magic-mode');
saves.length = 0;
await click(190, 200);
await eventually(() => page.evaluate(async () => {
    const { annotations } = (await import('/dev/js/editor.js')).editor;
    return annotations.some((a) => a.label === 'disc');
}), Boolean);
await settled(page);
found = await areas();
const disc = Math.PI * 110 * 110;
step('a SAM click fills the disc with the active class', Math.abs(found.disc - disc) / disc < 0.1,
     `${found.disc} px, the disc is ${Math.round(disc)}`);
step('one click is one save', saves.length === 1, `${saves.length}`);
await snap('semantic-sam-fill');

// ------------------------------------------------------------ unlabelled only
await pickClass('block');
await page.click('#brush-mode');
await page.check('#mask-only-unlabelled');
const before = found.disc;
await drag([[150, 200], [400, 200], [450, 200]]);
await settled(page);
found = await areas();
step('"Unpainted only" paints round what is labelled', found.disc === before && found.block > 2000,
     JSON.stringify(found));
await page.uncheck('#mask-only-unlabelled');

// ------------------------------------------------------------ the bucket and the polygon
await page.keyboard.press('f');
step('F takes the fill bucket', await page.locator('#fill-mode.active').count() === 1);
await pickClass('ground');
await page.check('#mask-only-unlabelled');
await click(620, 20);
await settled(page);
found = await areas();
const unlabelled = 640 * 480 - Object.values(found).reduce((s, n) => s + n, 0);
step('the bucket fills the unlabelled ground round the shapes', found.disc === before && unlabelled < 640 * 480 * 0.2,
     `${unlabelled} px left unlabelled`);
await page.uncheck('#mask-only-unlabelled');

await pickClass('block');
await page.keyboard.press('p');
for (const [x, y] of [[360, 150], [580, 150], [580, 380], [360, 380]]) await click(x, y);
await click(360, 150);
await settled(page);
found = await areas();
step('a closed polygon fills the block', found.block >= 220 * 230 * 0.95, JSON.stringify(found));
await snap('semantic-editor');

// ------------------------------------------------------------ the eraser and the brush size
await page.keyboard.press('e');
const sizeBefore = Number(await page.inputValue('#mask-size'));
await page.keyboard.press(']');
await page.keyboard.press(']');
const sizeAfter = Number(await page.inputValue('#mask-size'));
step('] grows the brush', sizeAfter > sizeBefore, `${sizeBefore} -> ${sizeAfter}`);
await page.mouse.move(300, 300);
await page.keyboard.down('Control');
await page.mouse.wheel(0, 100);
await page.keyboard.up('Control');
const sizeWheel = Number(await page.inputValue('#mask-size'));
step('Ctrl+scroll shrinks the brush', sizeWheel < sizeAfter, `${sizeAfter} -> ${sizeWheel}`);
await page.mouse.move(300, 300);
await page.keyboard.down('Control');
await page.mouse.wheel(0, -100);
await page.keyboard.up('Control');
// With another class picked, the eraser leaves the disc alone.
const picked = () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.className);
await pickClass('block');
step('the eraser is picked for the block', await eventually(picked, (c) => c === 'block') === 'block');
await drag([[110, 200], [270, 200]]);
await settled(page);
const kept = await areas();
step('the eraser leaves classes that are not picked', kept.disc === found.disc, `${found.disc} -> ${kept.disc}`);
await pickClass('disc');
await eventually(picked, (c) => c === 'disc');
await drag([[110, 200], [270, 200]]);
await settled(page);
const erased = await areas();
step('the eraser clears the picked class', erased.disc < found.disc - 3000 && erased.block === found.block,
     `${found.disc} -> ${erased.disc}`);

// ------------------------------------------------------------ Shift and drag pans, and paints nothing
const view = () => page.evaluate(async () => {
    const { viewport, canvas } = (await import('/dev/js/editor.js')).editor;
    return { x: viewport.x, y: viewport.y, ready: canvas.classList.contains('vf-pan-ready'),
             panning: canvas.classList.contains('vf-panning') };
});
// Zoomed in, so there is somewhere to pan to: a fitted image stays centred.
const centre = await at(320, 240);
await page.mouse.move(centre.x, centre.y);
for (let i = 0; i < 4; i++) await page.mouse.wheel(0, -100);
const viewBefore = await view();
const from = await at(320, 240);
await page.mouse.move(from.x, from.y);
await page.keyboard.down('Shift');
step('Shift turns the cursor into a hand', (await view()).ready);
await page.mouse.down();
await page.mouse.move(from.x - 60, from.y - 30, { steps: 6 });
step('dragging shows the closed hand', (await view()).panning);
await page.mouse.up();
await page.keyboard.up('Shift');
const after = await view();
step('Shift and drag pans the view', Math.abs(after.x - viewBefore.x + 60) < 2 && Math.abs(after.y - viewBefore.y + 30) < 2,
     `${viewBefore.x},${viewBefore.y} -> ${after.x},${after.y}`);
await settled(page);
const panned = await areas();
step('panning with the eraser erases nothing', JSON.stringify(panned) === JSON.stringify(erased), JSON.stringify(panned));

// ------------------------------------------------------------ approve, export, import
await page.click('#approve-btn');
await settled(page);
const status = await api(`/projects/${PROJECT}/images?annotated=true`);
step('Approve stores the image as annotated', status.some((i) => i.filename === 'street0.png' && i.reviewed),
     JSON.stringify(status.map((i) => [i.filename, i.reviewed])));

const roundTrip = await page.evaluate(async (project) => {
    const exported = await fetch(`/api/v1/projects/${project}/exports`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ format: 'MASK', split_choices: ['train'], split_ratios: { train: 100 } }),
    });
    const zip = await exported.blob();
    const { upload_id: upload } = await (await fetch('/api/v1/uploads', { method: 'POST' })).json();
    const chunk = new FormData();
    chunk.append('chunk', zip, 'streets.zip');
    chunk.append('file_id', 'f0');
    chunk.append('chunk_index', '0');
    await fetch(`/api/v1/uploads/${upload}/chunks`, { method: 'PUT', body: chunk });
    const done = new FormData();
    done.append('file_id', 'f0');
    done.append('filename', 'streets.zip');
    done.append('total_chunks', '1');
    await fetch(`/api/v1/uploads/${upload}/files`, { method: 'POST', body: done });
    const made = await fetch('/api/v1/projects', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: 'StreetsAgain', setup_type: 'Semantic Segmentation',
                               classes: ['ground', 'block', 'disc'], upload_id: upload }),
    });
    return { exported: exported.status, made: made.status };
}, PROJECT);
const again = await eventually(() => areas('street0.png', 'StreetsAgain'), (found) => Object.keys(found).length);
step('label PNGs export and import into another project, pixel for pixel',
     roundTrip.exported === 200 && JSON.stringify(Object.entries(again).sort())
         === JSON.stringify(Object.entries(erased).sort()),
     `${JSON.stringify(roundTrip)} ${JSON.stringify(again)}`);
await page.evaluate(async () => (await fetch('/api/v1/projects/StreetsAgain', { method: 'DELETE' })).status);

// ------------------------------------------------------------ the map survives a reload
await page.reload();
await settled(page);
const painted = await eventually(() => page.evaluate(async () => {
    const { annotations } = (await import('/dev/js/editor.js')).editor;
    return annotations.filter((a) => a.type === 'mask').length;
}), (n) => n === Object.keys(erased).length);
step('the label map is back after a reload', painted === Object.keys(erased).length, `${painted} masks`);

// ------------------------------------------------------------ the scene models on offer
/** What the dialog runs on for a server with this GPU: the device it asks for, whether GPU can be picked, the note. */
const runsOn = async (gpu) => {
    await page.route('**/api/v1/devices', (route) => route.fulfill({
        json: { device: '', cuda_available: gpu === 'cuda', gpu, inference_installed: true },
    }));
    await visit(page, `${BASE}/annotation/${PROJECT}`);
    await page.click('#ai-preannotator-btn');
    await settled(page);
    await page.unroute('**/api/v1/devices');
    return page.evaluate(() => [document.getElementById('processing-unit').value,
        !document.getElementById('pa-gpu').disabled, !document.getElementById('cpu-warning').hidden].join());
};
const placed = [await runsOn('cuda'), await runsOn(null), await runsOn('mps')];
step("it runs on the server's GPU, NVIDIA's or Apple's, else on the CPU and says so",
     placed.join(' ') === 'cuda,true,false cpu,false,true mps,true,false', placed.join(' '));
const offered = await eventually(() => page.evaluate(() => {
    const menu = document.getElementById('custom-model-select');
    return { picked: menu.value, labels: [...menu.options].map((o) => o.textContent) };
}), ({ picked }) => picked);
step('EoMT small is picked, with EoMT large and UperNet beside it',
     offered.picked === 'eomt-small-coco'
         && ['EoMT small', 'EoMT large', 'UperNet ConvNeXt-T'].every((name) => offered.labels.includes(name)),
     JSON.stringify(offered));
step('no page errors', pageErrors.length === 0, pageErrors.join(' | '));

console.log(`RESULT ${passed} passed, ${failed} failed`);
await browser.close();
process.exit(failed ? 1 : 0);
