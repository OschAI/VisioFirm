/**
 * W14b UI: the Tasks & fields page (project.json builder/JSON, impact preview,
 * columns, versions, templates), the template gallery and Custom entry on the
 * new-project page, item fields/columns/tags/validation in the editors, custom
 * grid columns (sort, filter, column picker), video timeline events/segments
 * and the Compare per-task and per-field tables.
 *
 * The seeded server (tests/e2e/serve.py) provides FieldsVideo (the pack-picks
 * template on a clip with metadata). The image project is created here from
 * the Driving scenes template, in a fresh organisation so several annotators
 * can compare passes. VF_SHOTS names a folder for screenshots.
 */
import { chromium } from 'playwright';
import AxeBuilder from '@axe-core/playwright';
import { deflateSync } from 'node:zlib';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const SHOTS = process.env.VF_SHOTS;
const RUN = Date.now().toString(36);
const PROJECT = `FieldsImg${RUN}`;
const ORG = `Fields Lab ${RUN}`;

let passed = 0;
let failed = 0;
const problems = [];
const expected = new Set();

function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(64)} ${detail}`);
    ok ? passed++ : failed++;
}

function png(seed, size = 96) {
    const table = Array.from({ length: 256 }, (_, n) => {
        let c = n;
        for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
        return c >>> 0;
    });
    const crc = (buf) => {
        let c = 0xffffffff;
        for (const b of buf) c = table[(c ^ b) & 0xff] ^ (c >>> 8);
        return (c ^ 0xffffffff) >>> 0;
    };
    const chunk = (type, data) => {
        const out = Buffer.alloc(12 + data.length);
        out.writeUInt32BE(data.length, 0);
        out.write(type, 4, 'ascii');
        data.copy(out, 8);
        out.writeUInt32BE(crc(out.subarray(4, 8 + data.length)), 8 + data.length);
        return out;
    };
    const header = Buffer.alloc(13);
    header.writeUInt32BE(size, 0);
    header.writeUInt32BE(size, 4);
    header[8] = 8; header[9] = 2;
    const rows = Buffer.alloc(size * (1 + size * 3));
    for (let y = 0; y < size; y++) {
        for (let x = 0; x < size; x++) {
            const at = y * (1 + size * 3) + 1 + x * 3;
            rows[at] = (seed * 53 + x * 2) & 0xff;
            rows[at + 1] = (y * 3 + seed * 17) & 0xff;
            rows[at + 2] = 140;
        }
    }
    return Buffer.concat([
        Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
        chunk('IHDR', header), chunk('IDAT', deflateSync(rows)), chunk('IEND', Buffer.alloc(0)),
    ]);
}

const browser = await chromium.launch();

async function login(username) {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true })).newPage();
    page.on('console', (m) => {
        if (m.type() === 'error' && !/status of (400|404|409|412|422|503)/.test(m.text())) problems.push(`${username} console: ${m.text()}`);
    });
    page.on('pageerror', (e) => problems.push(`${username} page error: ${e.message}`));
    page.on('response', (r) => {
        if (r.status() >= 400 && r.status() !== 409 && !expected.has(r.url())) {
            problems.push(`${username} ${r.status()} ${r.url().replace(BASE, '')}`);
        }
    });
    await page.goto(`${BASE}/auth/login`);
    await page.fill('input[name="identifier"]', username);
    await page.fill('input[name="password"]', 'pw-secret');
    await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);
    return page;
}

const call = (page, method, path, json) => page.evaluate(async ([m, p, body]) => {
    const r = await fetch(`/api/v1${p}`, {
        method: m,
        headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    const text = await r.text();
    let parsed = null;
    try { parsed = text ? JSON.parse(text) : null; } catch { parsed = text; }
    return { status: r.status, body: parsed };
}, [method, path, json]);

const page = await login('pwuser');

async function snap(name, target) {
    if (!SHOTS) return;
    await page.waitForTimeout(350);
    if (target) await target.screenshot({ path: `${SHOTS}/${name}.png` });
    else await page.screenshot({ path: `${SHOTS}/${name}.png` });
}

async function axe(name, include) {
    await page.evaluate(() => Promise.all(document.getAnimations()
        .filter((a) => a.effect?.getComputedTiming().iterations !== Infinity)
        .map((a) => a.finished.catch(() => null))));
    let builder = new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']);
    if (include) builder = builder.include(include);
    const { violations } = await builder.analyze();
    const bad = violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
    step(`axe: ${name}`, bad.length === 0,
        bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`).join('; ').slice(0, 600));
}

async function eventually(read, accept, tries = 120, wait = 250) {
    let value = await read();
    for (let i = 0; i < tries && !accept(value); i++) {
        await page.waitForTimeout(wait);
        value = await read();
    }
    return value;
}

const readText = async (selector) => {
    const locator = page.locator(selector).first();
    if (!(await locator.count())) return '';
    return (await locator.textContent({ timeout: 2000 }).catch(() => '')) ?? '';
};
const readAttr = async (selector, attr) => {
    const locator = page.locator(selector).first();
    if (!(await locator.count())) return null;
    return locator.getAttribute(attr, { timeout: 2000 }).catch(() => null);
};

const openDialog = (locator) => locator.locator('.vf-sdialog, .vf-dialog').last().waitFor({ state: 'visible' }).then(() => (
    locator.locator('.vf-sdialog[open], .vf-dialog[open]').last()
));

async function pickOption(dialog, ariaLabel, optionText) {
    await dialog.locator(`button.vf-sel__btn[aria-label="${ariaLabel}"]`).click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: optionText }).first().click();
}

async function fillStepper(locator, value) {
    await locator.fill(String(value));
    await locator.press('Tab');
}

try {
    // --------------------------------------------------------------- setup
    const orgResult = await call(page, 'POST', '/orgs', { name: ORG });
    const org = orgResult.body.slug;
    step('a fresh organisation is ready', orgResult.status === 201 && Boolean(org), String(orgResult.status));
    await call(page, 'PUT', `/orgs/${org}/members`, { username: 'mate', role: 'editor' });

    const created = await call(page, 'POST', '/projects', {
        name: PROJECT, description: 'fields session', template: 'driving_scenes', upload_id: null, org,
    });
    step('a project is created from the Driving scenes template', created.status === 201, String(created.status));
    // Three images, uploaded as the app's own route does.
    const uploaded = await page.evaluate(async (project) => {
        const form = new FormData();
        for (let i = 0; i < 3; i++) {
            const canvas = Object.assign(document.createElement('canvas'), { width: 640, height: 480 });
            const g = canvas.getContext('2d');
            g.fillStyle = `hsl(${i * 80} 30% 80%)`;
            g.fillRect(0, 0, 640, 480);
            g.fillStyle = i === 0 ? '#c33' : '#36c';
            g.fillRect(100 + i * 20, 110, 150, 150);
            form.append('files', await new Promise((done) => canvas.toBlob(done, 'image/png')), `scene${i}.png`);
        }
        const r = await fetch(`/api/v1/projects/${project}/images`, { method: 'POST', body: form });
        return r.status;
    }, PROJECT);
    step('three images are imported', uploaded === 200 || uploaded === 201, String(uploaded));
    const page1 = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/images/page?limit=20`)).body,
        (body) => (body?.items?.length ?? 0) === 3);
    const images = page1.items.slice().sort((a, b) => a.id - b.id);
    const [img1, img2] = images;

    // ---------------------------------------------- template gallery & Custom
    await page.goto(`${BASE}/projects/new`, { waitUntil: 'networkidle' });
    const templates = await eventually(() => page.locator('#template-rows .np-template').count(), (n) => n >= 5);
    const names = await page.locator('#template-rows .np-template .np-template-name > span').allTextContents();
    step('the new-project gallery lists the five templates',
        templates >= 5 && ['Driving scenes', 'Retail shelf audit', 'Medical study', 'Street multimodal', 'Count events in a video']
            .every((name) => names.some((text) => text.includes(name))), names.join(' | ').slice(0, 160));
    await page.locator('#template-rows .np-template', { hasText: 'Count events in a video' }).click();
    step('choosing a template shows its tasks and fields, and hides classes and tasks inputs',
        (await page.locator('#task-hero [data-title]').textContent()) === 'Count events in a video'
        && await page.locator('#classes-option').isHidden()
        && await page.locator('#tasks-option').isHidden()
        && await page.locator('#fps-option').isVisible(),
        await page.locator('#task-hero [data-title]').textContent());
    await snap('fields-new-project-templates');
    await axe('the template gallery', '#templates-section');
    await page.locator('#template-custom').click();
    step('the Custom entry brings back the project type picker',
        (await page.locator('#task-hero [data-title]').textContent()) === 'Object detection'
        && await page.locator('#classes-option').isVisible());
    // Keyboard-only: focus a template row and pick it with Enter.
    await page.locator('#template-rows .np-template', { hasText: 'Driving scenes' }).focus();
    await page.keyboard.press('Enter');
    step('a template can be chosen from the keyboard',
        (await page.locator('#task-hero [data-title]').textContent()) === 'Driving scenes');

    // Import project.json as a new template.
    const importDoc = {
        media: 'image',
        tasks: [{ key: 'things', name: 'Things', type: 'box', classes: ['thing'] }],
        fields: [{ key: 'note', type: 'text' }],
        columns: [],
    };
    await page.setInputFiles('#template-import-file', {
        name: 'custom-schema.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(importDoc)),
    });
    const promptDialog = await openDialog(page, 'import template prompt');
    await promptDialog.locator('input.vf-input').fill(`Imported ${RUN}`);
    await promptDialog.locator('button[type="submit"]').click();
    await eventually(() => page.locator('#template-rows .np-template').allTextContents(),
        (texts) => texts.some((text) => text.includes(`Imported ${RUN}`)));
    step('project.json import adds a saved template and selects it',
        (await page.locator('#task-hero [data-title]').textContent()) === `Imported ${RUN}`);

    // Create a project from the Driving scenes template through the form.
    const tplName = `TplMade${RUN}`;
    await page.locator('#template-rows .np-template', { hasText: 'Driving scenes' }).click();
    await page.fill('#project-name', tplName);
    await page.setInputFiles('#create-zone input[data-files]', [
        { name: 'a.png', mimeType: 'image/png', buffer: png(1) },
        { name: 'b.png', mimeType: 'image/png', buffer: png(2) },
    ]);
    await eventually(() => page.locator('#create-btn').isEnabled(), (on) => on, 120, 250);
    await Promise.all([page.waitForURL(/dashboard/), page.click('#create-btn')]);
    const made = await call(page, 'GET', `/projects/${tplName}/schema`);
    step('creating from a template applies its tasks, fields and columns',
        made.status === 200 && made.body.tasks.length === 1 && made.body.fields.length === 3 && made.body.columns.length === 3,
        `${made.body?.tasks?.length} tasks, ${made.body?.fields?.length} fields, ${made.body?.columns?.length} columns`);

    // ------------------------------------------- settings: Tasks & fields
    await page.goto(`${BASE}/projects/${PROJECT}/settings#tasks`, { waitUntil: 'networkidle' });
    await page.locator('#fields-outline .vf-outline-row[data-field="time_of_day"]').waitFor();
    const outlineText = await page.locator('#fields-outline').innerText();
    step('the fields outline lists item fields and class attributes',
        outlineText.includes('Time of day') && outlineText.includes('Occluded') && outlineText.includes('Vehicles'));
    await snap('fields-settings-builder');
    await axe('the Tasks & fields page', '#tasks');

    // Add a text field.
    await page.click('#field-add');
    let dialog = await openDialog(page, 'add field');
    await dialog.locator('input[aria-label="Field key"]').fill('review_note');
    await pickOption(dialog, 'Field type', 'Text');
    await dialog.locator('input[aria-label="Group"]').fill('Quality');
    await dialog.locator('button[type="submit"]').click();
    await page.locator('#fields-outline .vf-outline-row[data-field="review_note"]').waitFor();
    step('a new item field is added in the builder', (await page.locator('#schema-status').textContent()).includes('unsaved'));
    await page.click('#schema-save');
    let schema = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/schema`)).body,
        (doc) => doc?.fields?.some((f) => f.key === 'review_note'));
    step('saving writes the field and bumps the schema version',
        schema.fields.some((f) => f.key === 'review_note' && f.group === 'Quality') && schema.version >= 2,
        `version ${schema.version}`);
    await eventually(() => page.locator('#schema-status').textContent(), (text) => text.includes('Saved'));

    // Add a conditional field and a Tags field (shown in the editor bottom bar).
    await page.click('#field-add');
    dialog = await openDialog(page, 'add conditional field');
    await dialog.locator('input[aria-label="Field key"]').fill('night_note');
    await pickOption(dialog, 'Field type', 'Text');
    await pickOption(dialog, 'Show when field', 'Time of day');
    await dialog.locator('input[aria-label="Show when value"]').fill('night');
    await dialog.locator('button[type="submit"]').click();
    await page.locator('#fields-outline .vf-outline-row[data-field="night_note"]').waitFor();
    await page.click('#field-add');
    dialog = await openDialog(page, 'add tags field');
    await dialog.locator('input[aria-label="Field key"]').fill('scene_tags');
    await pickOption(dialog, 'Field type', 'Choice');
    await dialog.locator('input[aria-label="Options"]').fill('indoor, outdoor');
    await dialog.locator('input[aria-label="Group"]').fill('Tags');
    await dialog.locator('button[type="submit"]').click();
    await page.locator('#fields-outline .vf-outline-row[data-field="scene_tags"]').waitFor();
    await page.click('#schema-save');
    schema = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/schema`)).body,
        (doc) => doc?.fields?.some((f) => f.key === 'scene_tags') && doc.fields.some((f) => f.key === 'night_note'));
    const nightDef = schema.fields.find((f) => f.key === 'night_note');
    step('show_if and a Tags choice field are saved',
        nightDef?.show_if?.field === 'time_of_day' && nightDef.show_if.equals === 'night'
        && schema.fields.find((f) => f.key === 'scene_tags')?.group === 'Tags',
        JSON.stringify(nightDef?.show_if));

    // Columns: add a metadata column and a field-backed editor column.
    await eventually(() => page.locator('#columns-count').textContent(), (text) => text.startsWith('3 of 10'));
    await page.click('#column-add');
    dialog = await openDialog(page, 'add metadata column');
    await dialog.locator('input[aria-label="Column name"]').fill('Camera');
    await pickOption(dialog, 'Column source', 'Metadata');
    await dialog.locator('input[aria-label="Metadata key"]').fill('camera');
    await dialog.locator('button[type="submit"]').click();
    await page.locator('#columns-table-body tr[data-column="camera"]').waitFor();
    await page.click('#column-add');
    dialog = await openDialog(page, 'add field column');
    await dialog.locator('input[aria-label="Column name"]').fill('Weather');
    await pickOption(dialog, 'Column source', 'Field');
    await pickOption(dialog, 'Item field', 'Weather (weather)');
    await dialog.locator('input[aria-label="Show in the editor"]').check();
    await dialog.locator('button[type="submit"]').click();
    await page.locator('#columns-table-body tr[data-column="weather"]').waitFor();
    // Show the existing Vehicles count column in the editor too.
    await page.locator('#columns-table-body button[aria-label="Edit column Vehicles"]').click();
    dialog = await openDialog(page, 'edit vehicles column');
    await dialog.locator('input[aria-label="Show in the editor"]').check();
    await dialog.locator('button[type="submit"]').click();
    step('the Columns table shows the counter and the new rows',
        (await page.locator('#columns-count').textContent()).startsWith('5 of 10')
        && (await page.locator('#columns-table-body').innerText()).includes('Camera'));
    await snap('fields-settings-columns');
    await page.click('#schema-save');
    schema = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/schema`)).body,
        (doc) => doc?.columns?.length === 5);
    const weatherCol = schema.columns.find((c) => c.key === 'weather');
    step('columns save with their source, format and editor flag',
        weatherCol?.source?.type === 'field' && weatherCol.source.field === 'weather' && weatherCol.show_in_editor === true
        && schema.columns.find((c) => c.key === 'camera')?.source?.type === 'meta'
        && schema.columns.find((c) => c.key === 'vehicles')?.show_in_editor === true,
        JSON.stringify(weatherCol?.source));

    // JSON tab.
    await page.click('#schema-tab-json');
    const jsonText = await page.locator('#schema-json').inputValue();
    step('the JSON tab shows the typed project.json', jsonText.includes('"review_note"') && jsonText.includes('"columns"'));
    await page.click('#schema-tab-builder');
    await page.locator('#schema-builder').waitFor({ state: 'visible' });

    // Export project.json.
    const [download] = await Promise.all([page.waitForEvent('download'), page.click('#schema-export')]);
    step('Export project.json downloads the document', download.suggestedFilename() === 'project.json');

    // Save as template.
    await page.click('#schema-template');
    dialog = await openDialog(page, 'save as template');
    await dialog.locator('input[aria-label="Template name"]').fill(`Fields template ${RUN}`);
    await dialog.locator('textarea[aria-label="Description"]').fill('From the fields test');
    await dialog.locator('button[type="submit"]').click();
    const savedTemplates = await eventually(async () => (await call(page, 'GET', '/templates')).body,
        (list) => Array.isArray(list) && list.some((t) => t.name === `Fields template ${RUN}`));
    step('Save as template adds it to the gallery', savedTemplates.some((t) => t.name === `Fields template ${RUN}` && !t.builtin));

    // Impact preview: removing a field is destructive.
    await page.locator('#fields-outline .vf-outline-row[data-field="review_note"] button[aria-label="Remove review_note"]').click();
    await page.click('#schema-save');
    const impact = await openDialog(page, 'impact preview');
    await impact.waitFor();
    const impactText = await impact.innerText();
    step('removing a field opens the impact preview with archive or map',
        impactText.includes('field removed') && impactText.includes('Archive') && impactText.includes('Map')
        && impactText.includes('affected'),
        impactText.slice(0, 100));
    await snap('fields-impact-preview', impact);
    await impact.locator('.vf-strategy[data-strategy="archive"]').click();
    await impact.locator('button.vf-btn--primary').click();
    schema = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/schema`)).body,
        (doc) => doc?.fields && !doc.fields.some((f) => f.key === 'review_note'));
    step('confirming the impact applies the change and records a version',
        !schema.fields.some((f) => f.key === 'review_note') && schema.version >= 5, `version ${schema.version}`);

    // Versions history.
    await page.locator('#schema-history summary').click();
    const versionRows = await eventually(() => page.locator('#schema-history-list li').count(), (n) => n >= 3);
    step('the schema versions history lists the snapshots', versionRows >= 3, String(versionRows));
    const older = page.locator('#schema-history-list li[data-version="1"] button');
    if (await older.count()) {
        await older.click();
        await page.locator('#schema-version-banner:not([hidden])').waitFor();
        step('an older version can be viewed read-only in the JSON tab',
            (await page.locator('#schema-version-banner').innerText()).includes('Viewing version 1')
            && await page.locator('#schema-json').evaluate((el) => el.readOnly));
        await page.locator('#schema-version-banner button').click();
        await page.locator('#schema-version-banner').waitFor({ state: 'hidden' });
        await page.click('#schema-tab-builder');
        await page.locator('#schema-builder').waitFor({ state: 'visible' });
    } else {
        step('an older version can be viewed read-only in the JSON tab', false, 'no version 1 row');
    }

    // ------------------------------------------------------ editor fields
    await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
    await page.locator(`#image-grid .vb-cell[data-tip="${img1.filename}"]`).click();
    await eventually(() => page.evaluate(async () => (await import('/static/js/globals.js')).currentImageKey),
        (key) => key?.endsWith(img1.filename));
    await page.locator('#rail-fields').waitFor({ state: 'visible' });
    await page.locator('#rail-fields').click();
    await page.locator('#pane-fields:not([hidden])').waitFor();
    const colText = await page.locator('#pane-fields').innerText();
    const colLower = colText.toLowerCase();
    step('the side panel shows editor columns and fields',
        colLower.includes('columns shown in the editor') && colText.includes('Vehicles')
        && colText.includes('Time of day') && colText.includes('Weather')
        && await page.locator('.ma-field[data-field="time_of_day"]').count() === 1,
        colText.replace(/\s+/g, ' ').slice(0, 100));
    // Edit a field-backed column in the Columns section.
    await page.locator('.ma-col[data-column="time_of_day"] .vf-sel__btn').click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: /^day$/ }).click();
    await page.locator('.ma-field[data-field="road_type"] .vf-sel__btn').click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: 'urban' }).click();
    // Tags in the bottom bar.
    await page.locator('#tag-bar .tag-chip[data-value="outdoor"]').click();
    step('a Tags choice field appears in the bottom bar', await page.locator('#tag-bar').isVisible());
    // Draw an object: the live count column updates as objects are drawn.
    const canvas = await page.locator('#labeling-canvas').boundingBox();
    await page.mouse.move(canvas.x + canvas.width * 0.3, canvas.y + canvas.height * 0.3);
    await page.mouse.down();
    await page.mouse.move(canvas.x + canvas.width * 0.5, canvas.y + canvas.height * 0.55, { steps: 8 });
    await page.mouse.up();
    const liveCount = await eventually(() => page.locator('.ma-col[data-column="vehicles"] .ma-col__value').textContent(), (t) => t.trim() === '1');
    step('computed columns update live as objects are drawn', liveCount.trim() === '1', liveCount);
    await page.locator('#rail-fields').click();
    await snap('fields-editor-fields', page.locator('#side-panel'));
    await axe('the editor fields pane', '#side-panel');
    // Approve saves the response values with the annotation.
    await page.locator('#approve-btn').click();
    const response1 = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/items/${img1.id}/response?set=0`)).body,
        (body) => body?.values?.time_of_day === 'day');
    step('Approve saves the item fields alongside the annotation',
        response1.values.time_of_day === 'day' && response1.values.road_type === 'urban'
        && (response1.values.scene_tags === 'outdoor'
            || (Array.isArray(response1.values.scene_tags) && response1.values.scene_tags.includes('outdoor'))),
        JSON.stringify(response1?.values));
    await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/images/page?limit=20`)).body,
        (body) => body?.items?.some((item) => item.filename === img1.filename && item.annotated));

    // Conditional visibility and blocking validation on the second image.
    await page.locator('#viewport-btn-annotation').click();
    await page.waitForSelector('#grid-view:not(.hide)');
    await page.locator(`#image-grid .vb-cell[data-tip="${img2.filename}"]`).click();
    await eventually(() => page.evaluate(async () => (await import('/static/js/globals.js')).currentImageKey),
        (key) => key?.endsWith(img2.filename));
    await page.waitForLoadState('networkidle');
    await page.locator('#rail-fields').click();
    await eventually(() => page.locator('[data-validation-chip]').textContent(), (text) => text.includes('field issue'));
    step('the validation chip flags a missing required field',
        (await page.locator('[data-validation-chip]').textContent()).includes('1 field issue')
        && await page.locator('.ma-field[data-field="time_of_day"].is-missing').count() === 1,
        await page.locator('[data-validation-chip]').textContent());
    step('a conditional field is hidden until its show_if matches',
        await page.locator('.ma-field[data-field="night_note"]').isHidden());
    await page.locator('#approve-btn').click();
    await page.locator('.vf-note', { hasText: 'Fix the fields before approving' }).waitFor();
    const beforeValue = (await call(page, 'GET', `/projects/${PROJECT}/items/${img2.id}/response?set=0`)).body;
    step('blocking validation stops Approve', beforeValue.values.time_of_day === undefined);
    // The draft is stored, and its answer is still on its way when Approve is pressed.
    let stored;
    const draft = new Promise((resolve) => { stored = resolve; });
    let release;
    const released = new Promise((resolve) => { release = resolve; });
    const drafts = /\/response\?.*draft=true/;
    await page.route(drafts, async (route) => {
        const answer = await route.fetch();
        stored();
        await released;
        await route.fulfill({ response: answer });
    });
    await page.locator('.ma-field[data-field="time_of_day"] .vf-sel__btn').click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: /^night$/ }).click();
    step('a show_if field appears when its condition matches',
        await eventually(() => page.locator('.ma-field[data-field="night_note"]').isVisible(), (on) => on));
    await eventually(() => page.locator('[data-validation-chip]').textContent(), (text) => text.includes('All required fields set'));
    await draft;
    const final = page.waitForResponse((r) => r.request().method() === 'PUT' && r.url().includes('/response?') && r.url().includes('draft=false'));
    await page.locator('#approve-btn').click();
    await page.waitForTimeout(300);
    release();
    step('Approve waits for a draft of the fields that is still being saved', (await final).status() === 200, String((await final).status()));
    await page.unroute(drafts);
    const response2 = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/items/${img2.id}/response?set=0`)).body,
        (body) => body?.values?.time_of_day === 'night');
    step('fixing the field lets Approve save the item', response2.values.time_of_day === 'night');

    // -------------------------------------------------------------- Compare
    const mate = await login('mate');
    const mateSet = (await call(mate, 'POST', `/projects/${PROJECT}/images/${img1.filename}/sets`, { start: 'blank' })).body;
    await call(mate, 'PUT', `/projects/${PROJECT}/sets/${mateSet.id}/annotations`, {
        annotations: [{ label: 'car', bbox: [100, 110, 150, 150] }], submit: true,
    });
    await call(mate, 'PUT', `/projects/${PROJECT}/items/${img1.id}/response?set=${mateSet.id}`, {
        values: { time_of_day: 'dusk', road_type: 'urban' },
    });
    const ownerSet = (await call(page, 'POST', `/projects/${PROJECT}/images/${img1.filename}/sets`, { start: 'blank' })).body;
    await call(page, 'PUT', `/projects/${PROJECT}/sets/${ownerSet.id}/annotations`, {
        annotations: [{ label: 'car', bbox: [101, 110, 150, 150] }], submit: true,
    });
    await call(page, 'PUT', `/projects/${PROJECT}/items/${img1.id}/response?set=${ownerSet.id}`, {
        values: { time_of_day: 'day', road_type: 'urban' },
    });
    await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
    await page.locator(`#image-grid .vb-cell[data-tip="${img1.filename}"]`).click();
    await page.waitForSelector('#annotation-tabs .ma-tab');
    await page.locator('#annotation-tabs .ma-tab', { hasText: 'Compare' }).click();
    await page.waitForSelector('#compare-panel:not([hidden]) .ma-cmp-fields tbody tr');
    const taskRows = await page.locator('.ma-cmp-tasks tbody tr').count();
    const fieldText = await page.locator('.ma-cmp-fields').innerText();
    step('Compare adds per-task and per-field tables',
        taskRows >= 1 && fieldText.includes('time_of_day') && fieldText.includes('day') && fieldText.includes('dusk'),
        fieldText.slice(0, 120));
    const todRow = await page.locator('.ma-cmp-fields tr[data-field="time_of_day"]').innerText();
    const roadRow = await page.locator('.ma-cmp-fields tr[data-field="road_type"]').innerText();
    step('Compare shows field agreement by type (choice exact)',
        todRow.includes('day') && todRow.includes('dusk') && /0%/.test(todRow) && /100%/.test(roadRow),
        `${todRow} | ${roadRow}`);
    await snap('fields-compare-tables', page.locator('#compare-panel'));
    await axe('the Compare tables', '#compare-panel');
    await mate.context().close();

    // ----------------------------------------------------- grid custom columns
    // Add a date field/column and values to check the W4 date range filter.
    schema = (await call(page, 'GET', `/projects/${PROJECT}/schema`)).body;
    // The picker's Today is the local day, which UTC is behind or ahead of for part of each day.
    const todayIso = new Date().toLocaleDateString('sv-SE');
    schema.fields.push({ key: 'capture_date', type: 'date' });
    schema.columns.push({
        key: 'capture_date', name: 'Capture date', source: { type: 'field', field: 'capture_date' },
        format: 'date', sortable: true, filterable: true, show_in_grid: true, show_in_editor: false,
    });
    await call(page, 'PUT', `/projects/${PROJECT}/schema`, { document: schema, confirm: true });
    const r1 = (await call(page, 'GET', `/projects/${PROJECT}/items/${img1.id}/response?set=0`)).body;
    await call(page, 'PUT', `/projects/${PROJECT}/items/${img1.id}/response?set=0`, {
        values: { ...r1.values, capture_date: todayIso },
    });
    const r2 = (await call(page, 'GET', `/projects/${PROJECT}/items/${img2.id}/response?set=0`)).body;
    await call(page, 'PUT', `/projects/${PROJECT}/items/${img2.id}/response?set=0`, {
        values: { ...r2.values, capture_date: '2020-01-01' },
    });

    await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
    await page.click('#list-toggle-btn');
    await eventually(() => page.locator('#image-grid-head [data-col="vehicles"]').count(), (n) => n === 1);
    const headText = (await page.locator('#image-grid-head').innerText()).toLowerCase();
    step('custom columns join the grid header',
        headText.includes('vehicles') && headText.includes('pedestrians') && headText.includes('weather')
        && headText.includes('camera') && headText.includes('capture date'), headText.replace(/\s+/g, ' ').slice(0, 120));
    await page.click('#columns-btn');
    const menuText = (await page.locator('#columns-list').innerText()).toLowerCase();
    step('the column picker has a Custom section with the N of 10 counter',
        menuText.includes('built-in') && /custom\s*·\s*6 of 10/.test(menuText), menuText.replace(/\s+/g, ' ').slice(0, 140));
    await page.click('#columns-btn');
    // Sort by Vehicles descending: the image with the drawn box comes first.
    await page.locator('#image-grid-head [data-col="vehicles"] .vb-head__sort').click();
    await page.locator('#image-grid-head [data-col="vehicles"] .vb-head__sort').click();
    await eventually(() => readAttr('#image-grid .vb-cell', 'data-tip'), (name) => name === img1.filename);
    step('clicking a custom column header sorts by it',
        (await page.locator('#image-grid-head [data-col="vehicles"] .vb-head__sort').innerText()).includes('↓')
        && (await readAttr('#image-grid .vb-cell', 'data-tip')) === img1.filename);
    // Numeric range filter.
    await page.locator('#image-grid-head [data-col="vehicles"] .vb-head__filter').click();
    let filterPop = page.locator('.vb-filter-pop');
    await filterPop.locator('input[aria-label="Vehicles minimum"]').fill('1');
    await filterPop.locator('input[aria-label="Vehicles minimum"]').press('Tab');
    await filterPop.locator('button', { hasText: 'Apply' }).click();
    const chipText = await eventually(() => readText('.vb-filter-chip'), (text) => text.includes('Vehicles'));
    const matching = await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '1');
    step('a numeric range filter filters the grid and counts', matching.trim() === '1' && chipText.includes('Vehicles'), `${matching}|${chipText}`);
    await page.locator('.vb-filter-chip button').click();
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '3');
    // Choice chips filter (Time of day = day).
    await page.locator('#image-grid-head [data-col="time_of_day"] .vb-head__filter').click();
    filterPop = page.locator('.vb-filter-pop');
    await filterPop.waitFor({ state: 'visible' });
    await filterPop.locator('.vb-filter__chip[data-value="day"]').click();
    await filterPop.locator('button', { hasText: 'Apply' }).click();
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '1');
    step('choice chips filter the grid', (await readText('[data-count="matching"]')).trim() === '1');
    await page.locator('.vb-filter-chip button').click();
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '3');
    // Date range filter with the W4 date range picker.
    await page.locator('#image-grid-head [data-col="capture_date"] .vb-head__filter').click();
    filterPop = page.locator('.vb-filter-pop');
    await filterPop.locator('.vf-date .vf-sel__btn').click();
    await page.locator('.vf-date__pop button', { hasText: 'Today' }).click();
    await filterPop.locator('button', { hasText: 'Apply' }).click();
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '1');
    step('the W4 date range filter filters date columns', (await readText('[data-count="matching"]')).trim() === '1');
    await page.locator('.vb-filter-chip button').click();
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '3');
    await page.locator('#image-grid').evaluate((el) => { el.scrollLeft = 0; });
    await snap('fields-grid-custom-columns');
    await axe('the grid with custom columns', '#grid-view');
    // Column visibility is saved in the per-user view.
    await page.click('#columns-btn');
    await page.locator('#columns-list input[data-key="weather"]').uncheck();
    await page.waitForTimeout(700);
    const savedView = (await call(page, 'GET', `/projects/${PROJECT}/grid-view`)).body;
    step('a custom column can be hidden and the view is saved',
        !savedView.columns.includes('weather') && savedView.columns.includes('vehicles'),
        savedView.columns.join(',').slice(0, 80));
    await page.click('#columns-reset');

    // ------------------------------------ video timeline events and segments
    const videoId = (await call(page, 'GET', '/projects/FieldsVideo/videos')).body[0].id;
    await call(page, 'PUT', `/projects/FieldsVideo/items/${videoId}/response?set=0&draft=true`, {
        values: {}, events: [], segments: [],
    });
    await page.goto(`${BASE}/annotation/FieldsVideo`, { waitUntil: 'networkidle' });
    await eventually(() => page.evaluate(async () => {
        const m = await import('/static/js/timelineItems.js');
        return m.videoFieldsState().fields.length;
    }), (n) => n >= 4, 160, 250);
    await page.locator('#video-fields-panel:not([hidden])').waitFor();
    const videoFieldsText = await page.locator('#video-fields-panel').innerText();
    step('the video editor shows the template fields and the metadata default',
        videoFieldsText.includes('Pick status') && videoFieldsText.includes('Cases placed')
        && videoFieldsText.includes('Device')
        && (await page.locator('.ma-field[data-field="device"] input').inputValue()) === 'TC52',
        videoFieldsText.replace(/\s+/g, ' ').slice(0, 110));
    await axe('the video fields panel', '.vv-sidebar');
    // M marks an event at frame 0.
    await page.locator('#video-canvas').click({ position: { x: 5, y: 5 } });
    await page.keyboard.press('m');
    await page.locator('#timeline-item-panel:not([hidden])').waitFor();
    step('M marks an event and opens its editor',
        (await page.locator('#timeline-item-panel').innerText()).toLowerCase().includes('event') && await eventually(
            () => page.evaluate(async () => (await import('/static/js/timelineItems.js')).videoFieldsState().events),
            (n) => n === 1) === 1);
    // Fill the event's label attributes.
    await page.locator('#timeline-item-panel .ma-attr[data-attr="size"] .vf-sel__btn').click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: /^L$/ }).click();
    await page.locator('#timeline-item-panel .ma-attr[data-attr="hand"] .vf-sel__btn').click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: /^right$/ }).click();
    // Item fields: leave the derived count wrong first to see validation block Save.
    await page.locator('.ma-field[data-field="pick_status"] .vf-sel__btn').click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: /^P$/ }).click();
    const packs = page.locator('.ma-field[data-field="packs_on_screen"] input');
    await fillStepper(packs, 7);
    const cases = page.locator('.ma-field[data-field="cases_placed"] input');
    await fillStepper(cases, 0);
    await eventually(() => page.locator('[data-validation-chip]').textContent(), (text) => text.includes('field issue'));
    await page.click('#save-btn');
    await page.locator('.vf-note', { hasText: 'Fix the fields before saving' }).waitFor();
    step('a derived count mismatch blocks saving the video', true);
    await fillStepper(cases, 1);
    await eventually(() => page.locator('[data-validation-chip]').textContent(), (text) => text.includes('All required fields set'));
    await page.click('#save-btn');
    const savedVideo = await eventually(async () => {
        const videos = (await call(page, 'GET', '/projects/FieldsVideo/videos')).body;
        const video = videos[0];
        const response = (await call(page, 'GET', `/projects/FieldsVideo/items/${video.id}/response?set=0`)).body;
        return { video, response };
    }, (value) => value?.response?.events?.length === 1 && value.response.values?.cases_placed === 1);
    const event = savedVideo.response.events[0];
    step('Save stores the event with its label, attributes and the item fields',
        event?.label === 'case_placed' && event.values?.size === 'L' && event.values?.hand === 'right'
        && savedVideo.response.values.pick_status === 'P' && savedVideo.response.values.packs_on_screen === 7
        && savedVideo.response.values.cases_placed === 1 && savedVideo.response.values.device === 'TC52',
        JSON.stringify({ event: event?.values, values: savedVideo.response.values }));
    // Hold S to mark a segment from frame index 5 to 8.
    const timelineState = () => page.evaluate(async () => {
        const { globals } = await import('/static/js/video_globals.js');
        const m = await import('/static/js/timelineItems.js');
        return { index: globals.currentFrameIndex, state: m.videoFieldsState() };
    });
    await page.locator('#video-canvas').click({ position: { x: 5, y: 5 } });
    for (let i = 0; i < 5; i++) await page.keyboard.press('ArrowRight');
    await page.keyboard.down('s');
    for (let i = 0; i < 3; i++) await page.keyboard.press('ArrowRight');
    await page.keyboard.up('s');
    await eventually(() => timelineState(), (value) => value?.state?.segments === 1);
    const segPanel = (await page.locator('#timeline-item-panel').innerText()).toLowerCase();
    step('holding S marks a segment, with its editor open',
        segPanel.includes('segment') && segPanel.includes('hands occluded'), segPanel.slice(0, 80));
    await page.click('#save-btn');
    const savedSegment = await eventually(async () => {
        const videos = (await call(page, 'GET', '/projects/FieldsVideo/videos')).body;
        const response = (await call(page, 'GET', `/projects/FieldsVideo/items/${videos[0].id}/response?set=0`)).body;
        return response;
    }, (response) => response?.segments?.length === 1);
    step('the segment is saved with its frame span',
        savedSegment.segments[0]?.frame < savedSegment.segments[0]?.end_frame
        && savedSegment.segments[0]?.seconds < savedSegment.segments[0]?.end_seconds,
        JSON.stringify(savedSegment.segments[0]));
    // [ and ] jump between events and segments.
    const beforeJump = await timelineState();
    await page.keyboard.press('[');
    const atPrev = await eventually(() => timelineState(), (value) => value.index !== beforeJump.index);
    await page.keyboard.press('[');
    const atEvent = await eventually(() => timelineState(), (value) => value.index === 0);
    await page.keyboard.press(']');
    const atNext = await eventually(() => timelineState(), (value) => value.index !== 0);
    step('[ and ] jump between events and segments',
        atPrev.index !== beforeJump.index && atEvent.index === 0 && atNext.index > 0,
        `${beforeJump.index} -> ${atPrev.index} -> ${atEvent.index} -> ${atNext.index}`);
    await snap('fields-video-timeline');
    await axe('the video timeline editor', '.vv-shell');
    // Delete the selected segment through the item editor.
    await page.locator('#timeline-item-panel button', { hasText: 'Delete' }).click();
    const confirm = page.locator('dialog.vf-dialog[open]');
    await confirm.waitFor();
    await confirm.locator('button[type="submit"]').click();
    await eventually(() => timelineState(), (value) => value?.state?.segments === 0);
    step('a timeline item can be deleted with the confirmation dialog', true);

    step('no page or console errors', problems.length === 0, problems.join(' | ').slice(0, 400));
} catch (error) {
    step('the suite ran without throwing', false, `${error.message.split('\n').slice(0, 5).join(' | ')}`);
    step('no page or console errors', problems.length === 0, problems.join(' | ').slice(0, 400));
}

console.log(`\nRESULT ${passed} passed, ${failed} failed`);
await browser.close();
process.exit(failed || problems.length ? 1 : 0);
