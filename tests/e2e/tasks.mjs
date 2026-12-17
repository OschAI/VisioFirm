/**
 * A Multi-task project in a real browser: the task switcher, the tools and
 * class bar that follow it, the other tasks hidden, dimmed or in full, one
 * save for every task, and the settings' Tasks card.
 *
 * Expects `tests/e2e/serve.py` running with its `Corners` project: two
 * 640 x 480 pictures (a red disc and a blue block) and three tasks, Objects
 * (boxes: disc, block), Outlines (polygons: disc) and Weather (the picture's
 * class: sunny, rain). VF_SHOTS names a folder for screenshots.
 */

import { chromium } from 'playwright';
import AxeBuilder from '@axe-core/playwright';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const PROJECT = 'Corners';
const SHOTS = process.env.VF_SHOTS;

let passed = 0;
let failed = 0;
const pageErrors = [];

function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(60)} ${detail}`);
    ok ? passed++ : failed++;
}

const browser = await chromium.launch();
const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
page.on('pageerror', (e) => pageErrors.push(e.message));
const snap = async (name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };

/** No serious or critical axe violation inside ``include`` (or the whole page). */
async function axe(name, include) {
  let builder = new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']);
  if (include) builder = builder.include(include);
  const { violations } = await builder.analyze();
  const bad = violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
  step(`axe: ${name}`, bad.length === 0,
       bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)
         .join('; ').slice(0, 600));
}

await page.goto(`${BASE}/auth/login`);
await page.fill('input[name="identifier"]', 'pwuser');
await page.fill('input[name="password"]', 'pw-secret');
await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

const api = (path, init) => page.evaluate(async ([p, i]) => {
    const r = await fetch(`/api/v1${p}`, i);
    return r.status === 204 ? null : r.json();
}, [path, init]);
const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
const state = () => page.evaluate(async () => {
    const g = await import('/static/js/globals.js');
    const shown = (id) => { const b = document.getElementById(id); return Boolean(b) && !b.hidden; };
    return {
        task: g.activeTask?.key,
        mode: g.mode,
        classes: [...document.querySelectorAll('#class-tags-container .class-tag')].map((t) => t.dataset.class),
        title: document.getElementById('class-bar-task')?.textContent,
        rect: shown('rect-mode'),
        polygon: shown('polygon-mode'),
        magic: shown('magic-mode'),
        annotations: g.annotations.map((a) => ({ task: a.task, type: a.type, label: a.label })),
    };
});
const eventually = async (read, accept) => {
    let value = await read();
    for (let i = 0; i < 120 && !accept(value); i++) {
        await page.waitForTimeout(250);
        value = await read();
    }
    return value;
};

// Start from nothing, so the suite can run again on the same server.
for (const image of ['corner0.png', 'corner1.png']) {
    await api(`/projects/${PROJECT}/images/${image}/annotations`, json('PUT', { annotations: [] }));
}

// --------------------------------------------------------------------- the editor
await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
await page.locator('#image-grid .vb-cell[data-tip="corner0.png"]').click();
await eventually(() => page.evaluate(async () => (await import('/static/js/globals.js')).currentImageKey),
                 (key) => key?.endsWith('corner0.png'));
await page.waitForLoadState('networkidle');

const chips = await page.locator('#task-strip .task-chip').allTextContents();
step('the switcher shows the three tasks', chips.length === 3 && /Objects/.test(chips[0]) && /Weather/.test(chips[2]),
     chips.join(' | '));
let now = await state();
step('the first task is active, with its tools and classes',
     now.task === 'objects' && now.mode === 'rect' && now.rect && !now.polygon
         && JSON.stringify(now.classes) === '["disc","block"]' && now.title === 'Objects classes',
     JSON.stringify(now));

const canvas = await page.locator('#labeling-canvas').boundingBox();
const at = (fx, fy) => [canvas.x + canvas.width * fx, canvas.y + canvas.height * fy];
await page.mouse.move(...at(0.30, 0.30));
await page.mouse.down();
await page.mouse.move(...at(0.45, 0.55), { steps: 10 });
await page.mouse.up();
now = await state();
step('a box drawn is filed under Objects', now.annotations.some((a) => a.task === 'objects' && a.type === 'rect'),
     JSON.stringify(now.annotations));

await page.keyboard.press('Alt+2');
now = await state();
step('Alt+2 switches to Outlines: polygon tools and its classes',
     now.task === 'outlines' && now.mode === 'polygon' && now.polygon && now.magic && !now.rect
         && JSON.stringify(now.classes) === '["disc"]' && now.title === 'Outlines classes',
     JSON.stringify(now));
for (const [fx, fy] of [[0.60, 0.30], [0.80, 0.30], [0.80, 0.60], [0.60, 0.30]]) {
    await page.mouse.click(...at(fx, fy));
}
now = await state();
step('a polygon drawn is filed under Outlines',
     now.annotations.some((a) => a.task === 'outlines' && a.type === 'polygon'), JSON.stringify(now.annotations));
const dimmed = await page.evaluate(async () => {
    const g = await import('/static/js/globals.js');
    const box = g.annotations.find((a) => a.task === 'objects');
    return { visible: g.isAnnotationVisible(box), pickable: g.isAnnotationPickable(box) };
});
step('other tasks are dimmed by default: shown, not pickable', dimmed.visible && !dimmed.pickable,
     JSON.stringify(dimmed));
await snap('editor-outlines');
await axe('the multi-task editor');

await page.locator('#task-strip .task-chip', { hasText: 'Weather' }).click();
await page.locator('#class-tags-container .class-tag-label', { hasText: 'rain' }).click();
now = await state();
step('Weather takes the picture\'s class, and leaves the shapes alone',
     now.task === 'weather' && now.annotations.length === 3
         && now.annotations.some((a) => a.task === 'weather' && a.type === 'classification' && a.label === 'rain'),
     JSON.stringify(now.annotations));
const counts = await page.locator('#task-strip .task-chip__count').allTextContents();
step('the chips count each task\'s objects, and show the class', JSON.stringify(counts) === '["1","1","rain"]',
     JSON.stringify(counts));

await page.locator('#task-strip [data-other-tasks="hidden"]').click();
const hidden = await page.evaluate(async () => {
    const g = await import('/static/js/globals.js');
    return g.annotations.filter((a) => a.task !== 'weather').some((a) => g.isAnnotationVisible(a));
});
step('Hidden hides the other tasks', hidden === false);

// In full, another task's object can be picked, and the editor follows it.
await page.locator('#task-strip [data-other-tasks="full"]').click();
await page.locator('#select-mode').click();
await page.mouse.click(...at(0.37, 0.42));
now = await state();
step('Full: clicking another task\'s box selects it and switches to Objects', now.task === 'objects',
     JSON.stringify({ task: now.task, mode: now.mode }));
await snap('editor-full');

await page.locator('#approve-btn').click();
const saved = await eventually(() => api(`/projects/${PROJECT}/images/corner0.png/annotations`),
                               (body) => (body.annotations ?? []).length === 3);
const tasks = await api(`/projects/${PROJECT}/tasks`);
const keyOf = Object.fromEntries(tasks.map((t) => [t.id, t.key]));
step('Approve saves every task at once, each under its own',
     JSON.stringify(saved.annotations.map((a) => `${keyOf[a.task_id]}:${a.type}`).sort())
         === '["objects:rect","outlines:polygon","weather:classification"]',
     JSON.stringify(saved.annotations.map((a) => `${keyOf[a.task_id]}:${a.type}:${a.label}`)));

// After a reload the image's class is back on the Weather task.
await page.reload({ waitUntil: 'networkidle' });
await page.locator('#image-grid .vb-cell[data-tip="corner0.png"]').click();
await page.waitForLoadState('networkidle');
await page.keyboard.press('Alt+3');
const label = await eventually(() => page.evaluate(async () => (await import('/static/js/globals.js')).selectedLabel),
                               (value) => value === 'rain');
step('the class is back after a reload', label === 'rain', String(label));
await page.keyboard.press('Alt+1');
await page.locator('#task-strip .task-chip').first().waitFor();
await snap('editor-objects');

// ------------------------------------------------------------------ the export dialog
const formats = await page.locator('#export-modal .format-card').evaluateAll(
    (cards) => cards.map((c) => c.dataset.format));
// Boxes, polygons and an image's class have no file format in common: VisioFirm's own carries them all.
step('the export dialog offers only formats every task has, and VisioFirm\'s own',
     formats.includes('VISIOFIRM_JSONL') && !formats.includes('COCO') && !formats.includes('CSV'),
     formats.join(' '));
const exported = await page.evaluate(async (project) => {
    const r = await fetch(`/api/v1/projects/${project}/exports`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tasks: { objects: 'COCO', outlines: 'YOLO', weather: 'CSV' } }),
    });
    return r.status;
}, PROJECT);
step('each task exports its own way in one archive', exported === 200, String(exported));

// ------------------------------------------------------------------ the settings' Tasks card
await page.goto(`${BASE}/projects/${PROJECT}/settings#tasks`, { waitUntil: 'networkidle' });
const rows = await eventually(() => page.locator('#task-list li').count(), (n) => n === 3);
step('Settings lists the three tasks', rows === 3, String(rows));
await page.click('#task-add');
const closed = await page.locator('#task-picker .vf-task-picker__type:disabled').evaluateAll(
    (types) => types.map((t) => t.dataset.type));
step('the picker greys out the types this project cannot take',
     closed.includes('mask') && closed.includes('box3d'), closed.join(' '));
await snap('settings-tasks');
await axe('the settings Tasks card', '#tasks');
await page.click('#task-picker [data-type="obb"]');
await page.fill('#task-picker input[aria-label="Task name"]', 'Lanes');
await page.fill('#task-picker input[aria-label="Classes"]', 'lane, kerb');
await page.click('#task-picker button[type="submit"]');
const added = await eventually(() => api(`/projects/${PROJECT}/tasks`), (list) => list.length === 4);
step('a Rotated box task is added from the picker',
     added.some((t) => t.key === 'lanes' && t.type === 'obb' && t.classes.join() === 'lane,kerb'),
     JSON.stringify(added.map((t) => t.key)));

await page.click('#task-list li[data-task="lanes"] button[aria-label="Delete Lanes"]');
// The dialog's confirm reloads the page with a flash message.
await Promise.all([page.waitForURL(/flash=success/), page.click('#danger-confirm')]);
await page.waitForLoadState('networkidle');
const left = await eventually(() => api(`/projects/${PROJECT}/tasks`), (list) => list.length === 3);
step('an empty task is deleted, after the page\'s own dialog', left.length === 3,
     JSON.stringify(left.map((t) => t.key)));

// ------------------------------------------------------------------ presets: one task, no switcher
const presets = [
    { project: 'PresetObb', mode: 'rect', shown: ['rect-mode'], gone: ['polygon-mode'], saved: 'obbox' },
    { project: 'PresetSeg', mode: 'polygon', shown: ['polygon-mode', 'magic-mode'], gone: ['rect-mode'], saved: 'polygon' },
    { project: 'PresetCls', mode: null, shown: [], gone: ['rect-mode', 'polygon-mode'], saved: 'classification' },
];
for (const preset of presets) {
    await api(`/projects/${preset.project}/images/one.png/annotations`, json('PUT', { annotations: [] }));
    await page.goto(`${BASE}/annotation/${preset.project}`, { waitUntil: 'networkidle' });
    await page.locator('#image-grid .vb-cell[data-tip="one.png"]').click();
    await eventually(() => page.evaluate(async () => (await import('/static/js/globals.js')).currentImageKey),
                     (key) => key?.endsWith('one.png'));
    now = await state();
    const strip = await page.locator('#task-strip').isVisible();
    step(`${preset.project}: no switcher, its tools only`,
         !strip && !now.title && preset.shown.every((id) => now[id.replace('-mode', '')])
             && preset.gone.every((id) => !now[id.replace('-mode', '')]) && (!preset.mode || now.mode === preset.mode),
         JSON.stringify({ strip, mode: now.mode, rect: now.rect, polygon: now.polygon, magic: now.magic }));
    const area = await page.locator('#labeling-canvas').boundingBox();
    const spot = (fx, fy) => [area.x + area.width * fx, area.y + area.height * fy];
    if (preset.saved === 'classification') {
        await page.locator('#class-tags-container .class-tag-label', { hasText: 'block' }).click();
    } else if (preset.saved === 'polygon') {
        for (const [fx, fy] of [[0.30, 0.30], [0.50, 0.30], [0.50, 0.50], [0.30, 0.30]]) await page.mouse.click(...spot(fx, fy));
    } else {
        await page.mouse.move(...spot(0.30, 0.30));
        await page.mouse.down();
        await page.mouse.move(...spot(0.50, 0.50), { steps: 8 });
        await page.mouse.up();
    }
    await page.locator('#approve-btn').click();
    const kept = await eventually(() => api(`/projects/${preset.project}/images/one.png/annotations`),
                                  (body) => (body.annotations ?? []).length === 1);
    step(`${preset.project}: saves a ${preset.saved} under its one task`,
         kept.annotations?.[0]?.type === preset.saved && Number.isInteger(kept.annotations[0].task_id),
         JSON.stringify(kept.annotations?.map((a) => [a.type, a.label, a.task_id])));
}

// ------------------------------------------------------------------ the new-project picker
await page.goto(`${BASE}/projects/new`, { waitUntil: 'networkidle' });
await page.locator('.np-row[data-type="Multi-task"]').click();
await page.locator('#tasks-option:not([hidden]) .np-task').first().waitFor();
const taskRows = await page.locator('#task-rows .np-task').count();
const enhanced = await page.locator('#task-rows .vf-sel select.vf-select').count();
step('Multi-task asks for tasks, each with a VisioFirm type select',
     taskRows === 2 && enhanced === 2, `${taskRows} rows, ${enhanced} selects`);
await snap('new-project-tasks');
await axe('the new-project task picker', '#tasks-option');

step('no page errors', pageErrors.length === 0, pageErrors.join(' | '));
console.log(`RESULT ${passed} passed, ${failed} failed`);
await browser.close();
process.exit(failed ? 1 : 0);
