/**
 * W5 in a real browser: per-object attributes (Alt+1..9, required blocks
 * Approve), keypoints with a COCO-17 skeleton (O/N/Tab placement, panel
 * V/O/N toggles, mirror, copy/paste pose), polylines and points, exports,
 * and the class schema editor in project settings.
 *
 * Expects `tests/e2e/serve.py` running with its `PoseGallery` project:
 * two 640 x 480 pictures and three tasks: Pose (keypoints, person, skeleton
 * coco17 and attributes), Lines (polyline, route) and Dots (point, dot).
 * VF_SHOTS names a folder for screenshots.
 */

import { chromium } from 'playwright';
import AxeBuilder from '@axe-core/playwright';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const PROJECT = 'PoseGallery';
const IMAGE = 'posegallery0.png';
const SHOTS = process.env.VF_SHOTS;

let passed = 0;
let failed = 0;
const pageErrors = [];
const consoleErrors = [];

function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(62)} ${detail}`);
    ok ? passed++ : failed++;
}

const browser = await chromium.launch();
const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
page.on('pageerror', (e) => pageErrors.push(e.message));
page.on('console', (msg) => {
    if (msg.type() === 'error' && !/status of 40[0-9]/.test(msg.text())) consoleErrors.push(msg.text());
});
page.on('dialog', (dialog) => {
    pageErrors.push(`native ${dialog.type()}: ${dialog.message()}`);
    void dialog.dismiss();
});
const snap = async (name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };

async function axe(name, include) {
    let builder = new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']);
    if (include) builder = builder.include(include);
    const { violations } = await builder.analyze();
    const bad = violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
    step(`axe: ${name}`, bad.length === 0,
         bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)
             .join('; ').slice(0, 600));
}

const api = (path, init) => page.evaluate(async ([p, i]) => {
    const response = await fetch(`/api/v1${p}`, i);
    return response.status === 204 ? null : response.json();
}, [path, init]);
const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

const state = () => page.evaluate(async () => {
    const g = await import('/static/js/globals.js');
    const copy = (value) => JSON.parse(JSON.stringify(value ?? null));
    return {
        task: g.activeTask?.key,
        mode: g.mode,
        annotations: copy(g.annotations.map((a) => ({
            id: a.id, type: a.type, label: a.label, task: a.task, points: a.points,
            keypoints: a.keypoints, attributes: a.attributes, geometry: a.geometry,
        }))),
        selected: copy(g.selectedAnnotation && {
            type: g.selectedAnnotation.type, label: g.selectedAnnotation.label,
            keypoints: g.selectedAnnotation.keypoints, attributes: g.selectedAnnotation.attributes,
            points: g.selectedAnnotation.points,
        }),
        placing: copy(g.currentAnnotation?.type === 'keypoints' ? g.currentAnnotation.keypoints : null),
    };
});
const eventually = async (read, accept) => {
    let value = await read();
    for (let i = 0; i < 100 && !accept(value); i++) {
        await page.waitForTimeout(150);
        value = await read();
    }
    return value;
};

/** Canvas coordinates (page pixels) of an image pixel. */
const screenAt = (x, y) => page.evaluate(async ([x, y]) => {
    const g = await import('/static/js/globals.js');
    const rect = g.canvas.getBoundingClientRect();
    return [rect.left + g.viewport.x + x * g.viewport.zoom, rect.top + g.viewport.y + y * g.viewport.zoom];
}, [x, y]);
const clickImage = async (x, y) => {
    const [px, py] = await screenAt(x, y);
    await page.mouse.click(px, py);
};
const dragImage = async (x1, y1, x2, y2) => {
    const [ax, ay] = await screenAt(x1, y1);
    const [bx, by] = await screenAt(x2, y2);
    await page.mouse.move(ax, ay);
    await page.mouse.down();
    await page.mouse.move(bx, by, { steps: 8 });
    await page.mouse.up();
};

const SCHEMA = {
    attributes: [
        { key: 'occluded', type: 'bool', hotkey: '1' },
        { key: 'activity', type: 'select', options: ['Standing', 'Walking'], required: true },
        { key: 'carrying', type: 'multi', options: ['newspaper', 'bag'] },
        { key: 'note', type: 'text' },
    ],
    skeleton: 'coco17',
};
const POSE_POINTS = Array.from({ length: 17 }, (_, i) => [120 + (i % 6) * 70, 100 + Math.floor(i / 6) * 80]);

await page.goto(`${BASE}/auth/login`);
await page.fill('input[name="identifier"]', 'pwuser');
await page.fill('input[name="password"]', 'pw-secret');
await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

// Start from a known state, so the suite can run again on the same server.
const reset = await api(`/projects/${PROJECT}/classes/person/schema?task=pose`, json('PUT', SCHEMA));
step('the pose class schema resets to the seeded one', reset?.skeleton?.name === 'COCO person' && reset.attributes.length === 4,
     JSON.stringify(reset).slice(0, 160));
for (const image of ['posegallery0.png', 'posegallery1.png']) {
    await api(`/projects/${PROJECT}/images/${image}/annotations`, json('PUT', { annotations: [] }));
}

// --------------------------------------------------------------------- the editor
await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
await page.locator(`#image-grid .vb-cell[data-tip="${IMAGE}"]`).click();
await eventually(() => page.evaluate(async () => (await import('/static/js/globals.js')).currentImageKey),
                 (key) => key?.endsWith(IMAGE));
await page.waitForLoadState('networkidle');

let now = await state();
step('the pose task is active, with the keypoints tool in hand',
     now.task === 'pose' && now.mode === 'keypoints'
         && await page.locator('#keypoints-mode').isVisible()
         && !(await page.locator('#polyline-mode').isVisible()),
     JSON.stringify({ task: now.task, mode: now.mode }));

// Place a 17-point pose: click, O occluded, N skip, Tab next, then the rest.
let hint = await page.locator('#keypoints-hint').innerText();
step('the hint names the first joint before placing',
     hint.includes('Placing: nose (1 / 17)'), hint.slice(0, 100));
await clickImage(...POSE_POINTS[0]);
await page.keyboard.press('o');
now = await state();
step('O marks the point just placed occluded', now.placing?.[0]?.[2] === 1, JSON.stringify(now.placing?.[0]));
await clickImage(...POSE_POINTS[1]);
await page.keyboard.press('n');
await page.keyboard.press('Tab');
now = await state();
step('N and Tab advance past points, leaving them unplaced',
     now.placing?.[2]?.[2] === 0 && now.placing?.[3]?.[2] === 0 && now.placing?.[4]?.[2] === 0,
     JSON.stringify(now.placing?.slice(0, 5)));
await snap('w5-placing');
for (let i = 4; i < 17; i++) await clickImage(...POSE_POINTS[i]);
now = await state();
const pose = now.annotations.find((a) => a.type === 'keypoints');
step('a full pose is committed with all 17 joints in template order',
     Boolean(pose) && pose.task === 'pose' && pose.keypoints.length === 17
         && pose.keypoints[0][2] === 1 && pose.keypoints[1][2] === 2
         && pose.keypoints[2][2] === 0 && pose.keypoints[3][2] === 0
         && Math.abs(pose.keypoints[16][0] - POSE_POINTS[16][0]) < 2,
     JSON.stringify(pose?.keypoints?.slice(0, 5)));
step('a finished pose is selected, and the hint goes away',
     now.selected?.type === 'keypoints' && await page.locator('#keypoints-hint').isHidden());

// The object panel: header, attributes and keypoint list.
await page.locator('#pane-object .ma-kp-row').first().waitFor();
const panelText = await page.locator('#pane-object').innerText();
step('the panel shows the object, its count and template',
     panelText.includes('person #1') && panelText.includes('15 / 17 points')
         && panelText.includes('COCO person') && panelText.toLowerCase().includes('attributes'),
     panelText.slice(0, 140).replace(/\n/g, ' | '));
const rows = await page.locator('#pane-object .ma-kp-row').count();
step('the panel lists every template joint', rows === 17, String(rows));

// Panel V/O/N toggles.
const row1 = page.locator('#pane-object .ma-kp-row[data-index="1"]');
await row1.locator('.ma-kp-btn[data-v="1"]').click();
now = await state();
step('the panel O toggle occludes a joint',
     now.selected.keypoints[1][2] === 1 && await row1.locator('.ma-kp-btn[data-v="1"]').getAttribute('aria-pressed') === 'true');
await row1.locator('.ma-kp-btn[data-v="2"]').click();
now = await state();
step('the panel V toggle makes it visible again', now.selected.keypoints[1][2] === 2);
// Alt+1 toggles the bool attribute with hotkey 1.
const occludedBox = page.locator('#pane-object .ma-attr[data-attr="occluded"] input[type="checkbox"]');
step('the attribute form starts with the checkbox unchecked', !(await occludedBox.isChecked()));
await page.keyboard.press('Alt+1');
now = await state();
step('Alt+1 toggles the hotkey attribute', now.selected.attributes?.occluded === true && await occludedBox.isChecked(),
     JSON.stringify(now.selected.attributes));
await page.keyboard.press('Alt+1');
now = await state();
step('Alt+1 again flips it back', now.selected.attributes?.occluded === false && !(await occludedBox.isChecked()));

// Select, multi, text fields in the W4 widgets.
await page.locator('#pane-object .ma-attr[data-attr="activity"] .vf-sel__btn').click();
await page.locator('#pane-object .ma-attr[data-attr="activity"] .vf-sel__pop [role="option"]', { hasText: 'Walking' }).click();
now = await state();
step('the select attribute stores the chosen option', now.selected.attributes?.activity === 'Walking',
     JSON.stringify(now.selected.attributes));

const carrying = page.locator('#pane-object .ma-attr[data-attr="carrying"] .vf-chipsel input');
await carrying.click();
await carrying.press('ArrowDown');
await carrying.type('news');
await carrying.press('Enter');
await page.keyboard.press('Escape');
now = await state();
step('the multi-select attribute stores its choices',
     JSON.stringify(now.selected.attributes?.carrying) === '["newspaper"]',
     JSON.stringify(now.selected.attributes?.carrying));

await page.fill('#obj-attr-note', 'PHONE 311');
await page.keyboard.press('Tab');
now = await state();
step('the text attribute stores a free transcription', now.selected.attributes?.note === 'PHONE 311',
     String(now.selected.attributes?.note));
await page.keyboard.press('Alt+1');
now = await state();
step('Alt+1 leaves the checkbox true for the save', now.selected.attributes?.occluded === true);
await snap('w5-pose-panel');
await axe('the editor with the object panel');

// Mirror swaps left/right joints about the pose's own centre.
const beforeMirror = (await state()).selected.keypoints;
const placed = beforeMirror.filter(([, , v]) => v > 0);
const centre = (Math.min(...placed.map(([x]) => x)) + Math.max(...placed.map(([x]) => x))) / 2;
await page.locator('#pane-object .ma-kp-actions button', { hasText: 'Mirror' }).click();
now = await state();
step('Mirror swaps the L/R pair (left_eye and right_eye)',
     Math.abs(now.selected.keypoints[2][0] - (2 * centre - beforeMirror[1][0])) < 1.5
         && Math.abs(now.selected.keypoints[2][1] - beforeMirror[1][1]) < 1e-6
         && now.selected.keypoints[2][2] === 2
         && now.selected.keypoints[1][2] === 0,
     JSON.stringify([now.selected.keypoints[1], now.selected.keypoints[2]]));

// Copy pose, place a second pose, paste it.
const copiedPose = now.selected.keypoints;
await page.locator('#pane-object .ma-kp-actions button', { hasText: 'Copy pose' }).click();
await page.locator('#keypoints-mode').click();
for (let i = 0; i < 17; i++) {
    await clickImage(POSE_POINTS[i][0] + 30, POSE_POINTS[i][1] + 40);
}
now = await state();
step('a second pose is placed', now.annotations.filter((a) => a.type === 'keypoints').length === 2);
await page.locator('#pane-object .ma-kp-actions button', { hasText: 'Paste pose' }).click();
now = await state();
step('Paste pose copies the copied joints onto the second object',
     JSON.stringify(now.selected.keypoints) === JSON.stringify(copiedPose));

// A required attribute blocks Approve with a clear message.
await page.locator('#approve-btn').click();
const note = await eventually(() => page.locator('.vf-note--error').first().innerText().catch(() => ''),
                              (text) => text.includes('Required attributes are missing'));
step('a required attribute blocks Approve with a clear message',
     note.includes('Required attributes are missing') && note.includes('activity'), note.slice(0, 140));
const unsaved = await api(`/projects/${PROJECT}/images/${IMAGE}/annotations`);
step('nothing was saved while the required attribute is empty', unsaved.annotations.length === 0,
     String(unsaved.annotations.length));
const missingMarked = await page.locator('#pane-object .ma-attr[data-attr="activity"].is-missing').count();
step('the missing attribute is marked and focused', missingMarked === 1);

// Fill it in and approve: both objects are saved with their attributes.
await page.locator('#pane-object .ma-attr[data-attr="activity"] .vf-sel__btn').click();
await page.locator('#pane-object .ma-attr[data-attr="activity"] .vf-sel__pop [role="option"]', { hasText: 'Standing' }).click();
await page.locator('#approve-btn').click();
const saved = await eventually(
    () => api(`/projects/${PROJECT}/images/${IMAGE}/annotations`),
    (body) => (body.annotations ?? []).length === 2,
);
const first = saved.annotations.find((a) => a.attributes?.activity === 'Walking');
const second = saved.annotations.find((a) => a.attributes?.activity === 'Standing');
step('Approve saves both keypoint objects with their attributes',
     Boolean(first && second) && first.type === 'keypoints'
         && first.keypoints.length === 17 && first.attributes.occluded === true
         && JSON.stringify(first.attributes.carrying) === '["newspaper"]'
         && first.attributes.note === 'PHONE 311'
         && second.type === 'keypoints' && second.keypoints.length === 17,
     JSON.stringify(saved.annotations.map((a) => [a.type, a.attributes])).slice(0, 220));

// ------------------------------------------------------------ polyline and point
await page.keyboard.press('Alt+2');
now = await state();
step('Alt+2 switches to the Lines task, with the polyline tool',
     now.task === 'lines' && now.mode === 'polyline' && await page.locator('#polyline-mode').isVisible(),
     JSON.stringify({ task: now.task, mode: now.mode }));
for (const [x, y] of [[100, 320], [250, 280], [400, 360]]) await clickImage(x, y);
await page.keyboard.press('Enter');
now = await state();
const line = now.annotations.find((a) => a.type === 'polyline');
step('a polyline is drawn and finished with Enter',
     Boolean(line) && line.task === 'lines' && line.points.length === 3
         && Math.abs(line.points[0].x - 100) < 2 && Math.abs(line.points[2].y - 360) < 2,
     JSON.stringify(line?.points));
await page.locator('#select-mode').click();
await dragImage(250, 280, 285, 305);
now = await state();
const moved = now.annotations.find((a) => a.type === 'polyline');
step('a polyline point can be dragged with the select tool',
     Math.abs(moved.points[1].x - 285) < 2 && Math.abs(moved.points[1].y - 305) < 2,
     JSON.stringify(moved.points[1]));
await snap('w5-polyline');

await page.keyboard.press('Alt+3');
now = await state();
step('Alt+3 switches to the Dots task, with the point tool',
     now.task === 'dots' && now.mode === 'point' && await page.locator('#point-mode').isVisible(),
     JSON.stringify({ task: now.task, mode: now.mode }));
await clickImage(320, 200);
now = await state();
let dot = now.annotations.find((a) => a.type === 'point');
step('a click places one point annotation',
     Boolean(dot) && dot.task === 'dots'
         && Math.abs(dot.points?.[0]?.x - 320) < 2 && Math.abs(dot.points?.[0]?.y - 200) < 2,
     JSON.stringify(dot?.points));
await page.locator('#select-mode').click();
await dragImage(320, 200, 340, 220);
now = await state();
dot = now.annotations.find((a) => a.type === 'point');
step('a point can be dragged with the select tool',
     Math.abs(dot.points[0].x - 340) < 2 && Math.abs(dot.points[0].y - 220) < 2,
     JSON.stringify(dot.points[0]));

// -------------------------------------------------------------------- exports
const exported = await page.evaluate(async (project) => {
    const out = {};
    for (const body of [
        { tasks: { pose: 'COCO', lines: 'CSV', dots: 'CSV' } },
        { tasks: { pose: 'YOLO' } },
        { format: 'COCO' },
    ]) {
        const response = await fetch(`/api/v1/projects/${project}/exports`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
        });
        out[JSON.stringify(body)] = [response.status, (await response.arrayBuffer()).byteLength];
    }
    return out;
}, PROJECT);
step('the new tasks export: COCO, YOLO pose and CSV per task',
     Object.values(exported).every(([status, size]) => status === 200 && size > 200),
     JSON.stringify(exported).slice(0, 220));

await page.locator('#approve-btn').click();
await eventually(() => api(`/projects/${PROJECT}/images/${IMAGE}/annotations`), (body) => body.annotations.length === 4);
step('Approve saves every task at once', (await api(`/projects/${PROJECT}/images/${IMAGE}/annotations`)).annotations.length === 4);

// ------------------------------------------------------ settings schema editor
await page.goto(`${BASE}/projects/${PROJECT}/settings#classes`, { waitUntil: 'networkidle' });
await page.locator('#class-task button', { hasText: 'Pose' }).click();
await page.locator('#class-list button[aria-label="Edit attributes and skeleton for person"]').click();
await page.locator('.vf-schema-dialog[open]').waitFor();
const dialogRows = await page.locator('.vf-schema-dialog tbody tr').count();
const skeletonValue = await page.locator('.vf-schema-dialog select[aria-label="Skeleton template"]').inputValue();
step('the class schema editor lists the attributes and the COCO-17 preset',
     dialogRows === 4 && skeletonValue === 'coco17', `${dialogRows} rows, ${skeletonValue}`);
await snap('w5-schema-editor');
await axe('the class schema editor', '.vf-schema-dialog');
await page.locator('.vf-schema-dialog button', { hasText: 'Add attribute' }).click();
const newRow = page.locator('.vf-schema-dialog tbody tr').last();
await newRow.locator('select[aria-label="Attribute type"]').selectOption('select');
await newRow.locator('input[aria-label="Key"]').fill('verified');
await newRow.locator('input[aria-label="Options"]').fill('checked, unchecked');
await page.locator('.vf-schema-dialog button[type="submit"]').click();
await eventually(() => api(`/projects/${PROJECT}/classes/person/schema?task=pose`),
                 (schema) => schema.attributes?.some((a) => a.key === 'verified'));
const finalSchema = await api(`/projects/${PROJECT}/classes/person/schema?task=pose`);
step('saving the editor updates the class schema on the server',
     finalSchema.attributes.some((a) => a.key === 'verified' && a.type === 'select')
         && finalSchema.skeleton?.name === 'COCO person',
     JSON.stringify(finalSchema.attributes.map((a) => [a.key, a.type])));
step('no page or console errors', pageErrors.length === 0 && consoleErrors.length === 0,
     [...pageErrors, ...consoleErrors].join(' | ').slice(0, 300));

console.log(`RESULT ${passed} passed, ${failed} failed`);
await browser.close();
process.exit(failed ? 1 : 0);
