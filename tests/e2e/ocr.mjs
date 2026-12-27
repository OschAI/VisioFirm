/**
 * An OCR project in a real browser: creating one from the Text recognition
 * preset, the reading-order panel (inline editor, confidence filter, Accept
 * >= 0.90, Enter next, Alt+Up/Down), the reading-order tool, drawing a text
 * box that reads at once, text search in the grid, and the OCR export formats.
 *
 * Expects `tests/e2e/serve.py` running with its `Signs` project: sign0.png
 * carries one accepted line ("Main St", order 3) and two predictions
 * ("60606" 0.96 order 1, "CONSTRUCTION" 0.62 order 2), and a deterministic
 * fake OCR engine reads "Read 60606" in any region. VF_SHOTS names a folder
 * for screenshots.
 */

import AxeBuilder from '@axe-core/playwright';
import { eventually, launch, settled, visit } from './waits.mjs';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const PROJECT = 'Signs';
const NEW_PROJECT = 'OcrCreated';
const SHOTS = process.env.VF_SHOTS;

let passed = 0;
let failed = 0;
const pageErrors = [];

function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(62)} ${detail}`);
    ok ? passed++ : failed++;
}

const browser = await launch();
const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
page.on('pageerror', (e) => pageErrors.push(e.message));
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

await page.goto(`${BASE}/auth/login`);
await page.fill('input[name="identifier"]', 'pwuser');
await page.fill('input[name="password"]', 'pw-secret');
await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

const api = (path, init) => page.evaluate(async ([p, i]) => {
    const r = await fetch(`/api/v1${p}`, i);
    return { status: r.status, body: r.status === 204 ? null : await r.json() };
}, [path, init]);
const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
// Reset the seeded project so the suite can run again on the same server.
await api(`/projects/${PROJECT}/images/sign1.png/annotations`, json('PUT', { annotations: [] }));
await api(`/projects/${PROJECT}/images/sign0.png/annotations`, json('PUT', {
    annotations: [{
        label: 'address', bbox: [40, 150, 200, 24], text: 'Main St', reading_order: 3,
        text_meta: { language: 'en', script: 'printed', legibility: 'legible', granularity: 'line' },
    }],
}));
await api(`/projects/${PROJECT}/images/sign0.png/predictions`, json('PUT', {
    replace: true,
    predictions: [
        {
            label: 'text', bbox: [40, 30, 220, 28], text: '60606', reading_order: 1, confidence: 0.96,
            origin: 'model:rapidocr',
            text_meta: { language: 'en', script: 'printed', legibility: 'legible', granularity: 'line', confidence: 0.96 },
        },
        {
            label: 'text', bbox: [40, 90, 240, 26], text: 'CONSTRUCTION', reading_order: 2, confidence: 0.62,
            origin: 'model:rapidocr',
            text_meta: { language: 'en', script: 'printed', legibility: 'legible', granularity: 'line', confidence: 0.62 },
        },
    ],
}));
// Remove an earlier run's OCR project before creating it again.
await api(`/projects/${NEW_PROJECT}`, { method: 'DELETE' });

// ---------------------------------------------------- creating an OCR project
await visit(page, `${BASE}/projects/new`);
await page.locator('.np-row[data-type="Text Recognition (OCR)"]').click();
const heroTitle = await page.locator('#task-hero [data-title]').textContent();
const hint = await page.locator('#classes-hint').textContent();
step('the OCR preset is on the new-project page, with optional classes',
    heroTitle === 'Text recognition (OCR)' && /Optional: entity types/.test(hint)
        && await page.locator('#ocr-language-option').isVisible(),
    `${heroTitle} | ${hint}`);
const png = Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
    'base64',
);
await page.fill('#project-name', NEW_PROJECT);
await page.fill('#ocr-language', 'fr');
await page.locator('#create-zone input[data-files]').setInputFiles([{ name: 'page.png', mimeType: 'image/png', buffer: png }]);
await page.locator('#create-zone [data-label]', { hasText: /ready to import/ }).waitFor();
await snap('new-project-ocr');
await axe('the new-project OCR form', '#new-project');
await Promise.all([page.waitForURL(/\/annotation\//), page.click('#create-btn')]);
const created = (await api(`/projects/${NEW_PROJECT}`)).body;
step('the OCR preset creates one text_region task with its default language',
    created?.setup_type === 'Text Recognition (OCR)' && created?.tasks?.length === 1
        && created.tasks[0].type === 'text_region' && created.tasks[0].config?.language === 'fr'
        && created.classes.length === 0,
    JSON.stringify({ setup: created?.setup_type, tasks: created?.tasks, classes: created?.classes }));

// ------------------------------------------------------------- the editor
await visit(page, `${BASE}/annotation/${PROJECT}`);
// Grid: the Text column and full-text search in the grid filters.
const cellText = await eventually(
    () => page.locator('#image-grid .vb-cell[data-tip="sign0.png"] [data-col="text"]').textContent().catch(() => null),
    (value) => Boolean(value),
);
step('the grid has a Text column showing the transcription',
    /60606/.test(cellText ?? '') && /Main St/.test(cellText ?? ''), cellText ?? '');
await page.fill('#text-search', '60606');
const names = await eventually(
    () => page.locator('#image-grid .vb-cell[data-tip]:visible').evaluateAll((cells) => cells.map((c) => c.dataset.tip)),
    (list) => list.length === 1 && list[0] === 'sign0.png',
);
step('grid text search shows only the image containing the text', JSON.stringify(names) === '["sign0.png"]',
    JSON.stringify(names));
await snap('grid-ocr');
await axe('the OCR grid', '#grid-view');
await page.fill('#text-search', '');
await eventually(() => page.locator('#image-grid .vb-cell[data-tip]:visible').count(), (n) => n >= 2);

// Pre-annotate (from the grid's toolbar) opens in OCR mode with the local engines.
await page.locator('#ai-preannotator-btn').click();
const ocrDialog = await page.locator('#pa-ocr-section').isVisible();
const engines = await eventually(() => page.locator('#ocr-engine option').count(), (n) => n >= 2);
step('Pre-annotate opens in OCR mode with the local engines',
    ocrDialog && engines >= 2, `visible=${ocrDialog} engines=${engines}`);
await snap('preannotation-ocr');
await page.locator('.pa-close').click();

await page.locator('#image-grid .vb-cell[data-tip="sign0.png"]').click();
const key = await eventually(
    () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.url),
    (value) => value?.endsWith('sign0.png'),
);
step('sign0.png opens in the editor', Boolean(key), String(key));
await eventually(() => page.locator('#ocr-list .ocr-input').count(), (n) => n === 3);

const panel = '#pane-text';
step('the Text lines panel is open with the summary',
    await page.locator(panel).isVisible()
        && (await page.locator('#ocr-summary').textContent()) === '3 lines · 1 accepted · 2 to check',
    await page.locator('#ocr-summary').textContent());
const values = await page.locator('#ocr-list .ocr-input').evaluateAll((inputs) => inputs.map((i) => i.value));
step('the lines are listed in reading order with an inline editor',
    JSON.stringify(values) === '["60606","CONSTRUCTION","Main St"]', JSON.stringify(values));
const summaryText = await page.locator('#ocr-summary').textContent();
step('the summary counts accepted lines and those still to check',
    summaryText === '3 lines · 1 accepted · 2 to check', summaryText);
// A selected line shows its metadata below the list, and it can be edited.
await page.locator('#ocr-list .ocr-input').nth(2).click();
await page.locator('#ocr-detail').waitFor();
await settled(page);
const detailTitle = await page.locator('#ocr-detail-title').textContent();
const detailLanguage = await page.locator('#ocr-detail .ocr-lang').inputValue();
step('selecting a line shows its language, script and legibility',
    detailTitle === 'Selected line · 3' && detailLanguage === 'en',
    `${detailTitle} | ${detailLanguage}`);
await page.locator('#ocr-detail button', { hasText: 'Handwritten' }).click();
const script = await page.evaluate(async () => {
    const { editor: g } = await import('/dev/js/editor.js');
    return g.annotations.find((a) => a.text === 'Main St')?.textMeta?.script;
});
step('the selected line metadata can be edited', script === 'handwritten', String(script));
await snap('editor-ocr');
await axe('the OCR editor', '#side-panel');

// Confidence filter.
await page.locator('#ocr-low-only').check();
const low = await page.locator('#ocr-list .ocr-input').evaluateAll((inputs) => inputs.map((i) => i.value));
step('"Show only confidence < 0.80" leaves the 0.62 line', JSON.stringify(low) === '["CONSTRUCTION"]',
    JSON.stringify(low));
await snap('editor-ocr-low');
await page.locator('#ocr-low-only').uncheck();

// Accept >= 0.90.
await page.locator('#ocr-accept').click();
const afterAccept = await page.locator('#ocr-summary').textContent();
const states = await page.evaluate(async () => {
    const { editor: g } = await import('/dev/js/editor.js');
    return g.annotations.filter((a) => a.task === 'text_region').map((a) => [a.text, a.isPreannotation]);
});
step('Accept >= 0.90 accepts only the 0.96 line', afterAccept === '3 lines · 2 accepted · 1 to check'
    && states.find(([t]) => t === '60606')?.[1] === false
    && states.find(([t]) => t === 'CONSTRUCTION')?.[1] === true,
    `${afterAccept} | ${JSON.stringify(states)}`);

// Enter moves to the next line.
const firstInput = page.locator('#ocr-list .ocr-input').first();
await firstInput.focus();
await page.keyboard.press('Enter');
const focused = await page.evaluate(() => document.activeElement?.getAttribute('aria-label'));
step('Enter moves to the next line', focused === 'Text of line 2', String(focused));
// Edit inline: update the second line and confirm it is in the canvas state.
await page.keyboard.type(' SITE');
const edited = await page.evaluate(async () => {
    const { editor: g } = await import('/dev/js/editor.js');
    return g.annotations.find((a) => a.text === 'CONSTRUCTION SITE') !== undefined;
});
step('the inline editor edits the transcription', edited);

// Alt+Down reorders from the input; Alt+Up from the canvas selection.
await page.keyboard.press('Alt+ArrowDown');
let order = await page.locator('#ocr-list .ocr-input').evaluateAll((inputs) => inputs.map((i) => i.value));
step('Alt+Down moves the focused line down',
    JSON.stringify(order) === '["60606","Main St","CONSTRUCTION SITE"]', JSON.stringify(order));
const orderNums = await page.evaluate(async () => {
    const { editor: g } = await import('/dev/js/editor.js');
    return g.annotations.filter((a) => a.task === 'text_region')
        .sort((a, b) => (a.readingOrder ?? 99) - (b.readingOrder ?? 99))
        .map((a) => `${a.readingOrder}:${a.text}`);
});
step('reading_order is renumbered 1..n after a reorder',
    orderNums.length === 3 && orderNums.every((line, i) => line.startsWith(`${i + 1}:`)),
    JSON.stringify(orderNums));
await page.locator('#ocr-list .ocr-input').nth(1).click();
await page.evaluate(() => { if (document.activeElement instanceof HTMLElement) document.activeElement.blur(); });
await page.keyboard.press('Alt+ArrowUp');
const afterUp = await page.evaluate(async () => {
    const { editor: g } = await import('/dev/js/editor.js');
    return g.annotations.filter((a) => a.task === 'text_region')
        .sort((a, b) => (a.readingOrder ?? 99) - (b.readingOrder ?? 99))
        .map((a) => a.text);
});
step('Alt+Up on the selected line moves it up',
    JSON.stringify(afterUp) === '["Main St","60606","CONSTRUCTION SITE"]', JSON.stringify(afterUp));

// Keyboard tool shortcuts: O picks the reading-order tool, T the text box.
await page.keyboard.press('o');
step('O picks the reading-order tool', await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.tool === 'order'));

// Reading-order tool: click the regions in sequence.
const points = await page.evaluate(async () => {
    const { editor: g } = await import('/dev/js/editor.js');
    const canvas = document.getElementById('labeling-canvas').getBoundingClientRect();
    const rects = g.annotations.filter((a) => a.task === 'text_region' && a.type !== 'polygon');
    return rects.map((a) => ({
        text: a.text,
        x: canvas.left + g.viewport.x + (a.x + a.width / 2) * g.viewport.zoom,
        y: canvas.top + g.viewport.y + (a.y + a.height / 2) * g.viewport.zoom,
    }));
});
const byText = Object.fromEntries(points.map((p) => [p.text, p]));
// The handle that turns a line hangs over its neighbour: a click there means the neighbour.
// Told in the canvas's own terms, so whichever line the handle of "Main St" lies over is moved under it.
const handle = await page.evaluate(async () => {
    const { editor: g } = await import('/dev/js/editor.js');
    const { ROTATION_LIFT } = await import('/dev/js/core/annotypes/obbHandles.js');
    const rects = g.annotations.filter((a) => a.task === 'text_region' && a.type !== 'polygon');
    const line = rects.find((a) => a.text === 'Main St');
    const above = rects.find((a) => a.text === 'CONSTRUCTION SITE');
    const lift = ROTATION_LIFT / g.viewport.zoom;
    const was = above.y;
    above.y = line.y - lift - above.height / 2;
    g.annotationsChanged();
    const canvas = document.getElementById('labeling-canvas').getBoundingClientRect();
    return {
        was,
        x: canvas.left + g.viewport.x + (line.x + line.width / 2) * g.viewport.zoom,
        y: canvas.top + g.viewport.y + (line.y - lift) * g.viewport.zoom,
    };
});
await page.mouse.click(handle.x, handle.y);
const overHandle = await page.evaluate(async (was) => {
    const { editor: g } = await import('/dev/js/editor.js');
    const first = g.annotations.find((a) => a.readingOrder === 1);
    g.annotations.find((a) => a.text === 'CONSTRUCTION SITE').y = was;
    g.annotationsChanged();
    return { text: first.text, handle: g.point };
}, handle.was);
step('a click on a line under another line\'s handle picks the line', overHandle.text === 'CONSTRUCTION SITE' && overHandle.handle < 0,
    JSON.stringify(overHandle));
// Picking the tool again starts a new run.
await page.click('#order-mode');
for (const text of ['Main St', 'CONSTRUCTION SITE', '60606']) {
    await page.mouse.click(byText[text].x, byText[text].y);
}
const toolOrder = await page.evaluate(async () => {
    const { editor: g } = await import('/dev/js/editor.js');
    return g.annotations.filter((a) => a.task === 'text_region')
        .sort((a, b) => (a.readingOrder ?? 99) - (b.readingOrder ?? 99))
        .map((a) => `${a.readingOrder}:${a.text}`);
});
step('the reading-order tool numbers regions by click order',
    JSON.stringify(toolOrder) === '["1:Main St","2:CONSTRUCTION SITE","3:60606"]', JSON.stringify(toolOrder));
const panelOrder = await eventually(
    () => page.locator('#ocr-list .ocr-input').evaluateAll((inputs) => inputs.map((i) => i.value)),
    (list) => list[0] === 'Main St',
);
step('the panel follows the reading-order tool', JSON.stringify(panelOrder) === '["Main St","CONSTRUCTION SITE","60606"]',
    JSON.stringify(panelOrder));
await snap('editor-ocr-order');

// Approve saves the edited, reordered lines.
await page.locator('#approve-btn').click();
const saved = await eventually(
    () => api(`/projects/${PROJECT}/images/sign0.png/annotations`),
    (r) => (r.body?.annotations ?? []).length === 3 && r.body.annotations.every((a) => a.reading_order),
);
step('Approve saves the transcriptions and reading order',
    saved.body?.annotations?.length === 3
        && saved.body.annotations.some((a) => a.text === 'CONSTRUCTION SITE')
        && saved.body.annotations.map((a) => a.text).includes('Main St'),
    JSON.stringify(saved.body?.annotations?.map((a) => [a.text, a.reading_order])));

// Export dialog (in the grid view's toolbar) offers every OCR format.
await page.locator('#viewport-btn-annotation').click();
await page.locator('#image-grid .vb-cell[data-tip="sign1.png"]').waitFor();
await page.locator('#export-btn').click();
const formats = await page.locator('#export-modal .format-card').evaluateAll((cards) => cards.map((c) => c.dataset.format));
step('the export dialog offers the OCR formats',
    ['COCO_TEXT', 'ICDAR_2013', 'ICDAR_2015', 'PAGE_XML', 'PADDLEOCR', 'TXT', 'JSONL', 'CSV', 'VISIOFIRM_JSONL']
        .every((f) => formats.includes(f)), formats.join(' '));
await page.locator('#export-modal .format-card[data-format="PAGE_XML"]').click();
await snap('export-ocr');
step('selecting a format enables Next', !(await page.locator('#next-export-button').isDisabled()));
await page.locator('#next-export-button').click();
const [exported] = await Promise.all([
    page.waitForResponse((r) => r.url().includes(`/projects/${PROJECT}/exports`) && r.request().method() === 'POST'),
    page.locator('#confirm-export').click(),
]);
const exportBody = JSON.parse(exported.request().postData() ?? '{}');
step('exporting as PAGE_XML succeeds',
    exported.status() === 200 && exportBody.format === 'PAGE_XML',
    `${exported.status()} ${exportBody.format}`);
await page.locator('#export-modal').waitFor({ state: 'hidden' });

// Read a region: open sign1.png, press T, draw a box; the text fills at once.
await page.locator('#image-grid .vb-cell[data-tip="sign1.png"]').click();
await eventually(
    () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.url),
    (value) => value?.endsWith('sign1.png'),
);
await eventually(() => page.locator('#ocr-summary').textContent(), (text) => text?.startsWith('0 lines'));
await page.locator('#labeling-canvas').waitFor({ state: 'visible' });
const canvasBox = await page.locator('#labeling-canvas').boundingBox();
await page.keyboard.press('t');
step('T picks the text box tool', await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.tool === 'rect'));
let read;
const reading = new Promise((done) => { read = done; });
await page.route('**/images/sign1.png/ocr', async (route) => { await reading; await route.continue(); });
await page.mouse.move(canvasBox.x + canvasBox.width * 0.35, canvasBox.y + canvasBox.height * 0.35);
await page.mouse.down();
await page.mouse.move(canvasBox.x + canvasBox.width * 0.62, canvasBox.y + canvasBox.height * 0.62, { steps: 8 });
await page.mouse.up();
const drawnLine = await eventually(() => page.locator('#ocr-summary').textContent(), (text) => text?.startsWith('1 line ·'), 3000);
step('its line is in the panel while the model still reads', drawnLine?.startsWith('1 line ·'), drawnLine);
read();
const readValue = await eventually(
    () => page.locator('#ocr-list .ocr-input').first().inputValue().catch(() => ''),
    (value) => value === 'Read 60606',
);
step('drawing a text box fills its transcription at once', readValue === 'Read 60606', readValue);
const readState = await page.evaluate(async () => {
    const { editor: g } = await import('/dev/js/editor.js');
    return g.annotations.filter((a) => a.task === 'text_region').map((a) => ({
        text: a.text, order: a.readingOrder, conf: a.textMeta?.confidence, proposal: a.isPreannotation,
    }));
});
step('the read region carries its confidence and reading order',
    readState.length === 1 && readState[0].text === 'Read 60606' && readState[0].order === 1
        && Math.abs((readState[0].conf ?? 0) - 0.94) < 0.01 && readState[0].proposal === false,
    JSON.stringify(readState));
await snap('editor-ocr-read-region');
await page.keyboard.press('Control+s');
const savedRead = await eventually(
    () => api(`/projects/${PROJECT}/images/sign1.png/annotations`),
    (r) => (r.body?.annotations ?? []).length === 1,
);
step('the read region saves with its transcription',
    savedRead.body?.annotations?.[0]?.text === 'Read 60606' && savedRead.body.annotations[0].reading_order === 1,
    JSON.stringify(savedRead.body?.annotations));
await axe('the OCR editor after reading a region', '#annotation-view');

// The OCR API route answers directly too (SDK / MCP parity of the contract).
const sync = await api(`/projects/${PROJECT}/images/sign1.png/ocr`, json('POST', { region: { bbox: [10, 10, 80, 30] } }));
step('POST /ocr reads a region synchronously',
    sync.status === 200 && sync.body.engine === 'rapidocr' && sync.body.text === 'Read 60606',
    JSON.stringify({ status: sync.status, text: sync.body?.text, engine: sync.body?.engine }));
const search = await api(`/projects/${PROJECT}/text?q=60606`);
step('GET /projects/{p}/text searches the transcriptions',
    search.status === 200 && search.body.total >= 2
        && search.body.matches.some((m) => m.image === 'sign1.png' && m.text === 'Read 60606'),
    JSON.stringify({ total: search.body?.total, images: search.body?.matches?.map((m) => m.image) }));

step('no page errors', pageErrors.length === 0, pageErrors.join(' | '));
console.log(`RESULT ${passed} passed, ${failed} failed`);
await browser.close();
process.exit(failed ? 1 : 0);
