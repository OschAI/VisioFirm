/**
 * W8: the data manager and analytics in a real browser. The filter builder
 * (rules, AND/OR groups, URL and saved-view persistence), the sort menu, bulk
 * actions on all matching images as tray jobs, editor time reporting, the
 * project Analytics page with tabs and CSV export, and the admin console's
 * Usage additions.
 *
 * Expects tests/e2e/serve.py running with `pwuser` and `mate`. Unique names per
 * run. VF_SHOTS names a folder for screenshots.
 */
import { mkdirSync } from 'node:fs';
import { chromium } from 'playwright';
import AxeBuilder from '@axe-core/playwright';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const SHOTS = process.env.VF_SHOTS;
const RUN = Date.now().toString(36);
const PROJECT = `DataMgr${RUN}`;
const ORG = `Data Lab ${RUN}`;

let passed = 0;
let failed = 0;
const problems = [];
const expected = new Set();

function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(66)} ${detail}`);
    ok ? passed++ : failed++;
}

const browser = await chromium.launch();

async function login(username) {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true })).newPage();
    page.on('console', (m) => {
        if (m.type() === 'error' && !/status of (400|404|409|412|422|503)/.test(m.text())) problems.push(`${username} console: ${m.text()}`);
    });
    page.on('pageerror', (e) => problems.push(`${username} page error: ${e.message}`));
    page.on('response', (r) => {
        if (r.status() >= 400 && r.status() !== 409 && !expected.has(r.url())) problems.push(`${username} ${r.status()} ${r.url().replace(BASE, '')}`);
    });
    await page.goto(`${BASE}/auth/login`);
    await page.fill('input[name="identifier"]', username);
    await page.fill('input[name="password"]', 'pw-secret');
    await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);
    return page;
}

const call = (page, method, path, json, headers = {}) => page.evaluate(async ([m, p, body, h]) => {
    const r = await fetch(`/api/v1${p}`, {
        method: m,
        headers: { ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...h },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    const text = await r.text();
    let parsed = null;
    try { parsed = text ? JSON.parse(text) : null; } catch { parsed = text; }
    return { status: r.status, body: parsed };
}, [method, path, json, headers]);

const page = await login('pwuser');
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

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
        bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`).join('; ').slice(0, 500));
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

/** Pick an option in an enhanced select inside `scope` (0-based nth). */
async function pickSelect(scope, index, text) {
    await scope.locator('.vf-sel__btn').nth(index).click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: text }).first().click();
}

async function applyFilter() {
    await page.locator('#filter-panel .vb-fb__actions button', { hasText: 'Apply filters' }).click();
    await page.waitForTimeout(200);
}

async function addRule(fieldLabel) {
    await page.locator('#filter-panel .vb-fb__add').first().click();
    // A new rule starts as Class; switch it to the wanted field.
    const rule = page.locator('#filter-panel .vb-fb__rule').last();
    if (fieldLabel !== 'Class') {
        await pickSelect(rule, 0, fieldLabel);
    }
    return page.locator('#filter-panel .vb-fb__rule').last();
}

try {
    // --------------------------------------------------------------- setup
    const org = (await call(page, 'POST', '/orgs', { name: ORG })).body.slug;
    await call(page, 'PUT', `/orgs/${org}/members`, { username: 'mate', role: 'editor' });
    const created = await call(page, 'POST', '/projects', {
        name: PROJECT, setup_type: 'Bounding Box', classes: ['car', 'dog'], org,
    });
    step('a project is created', created.status === 201, String(created.status));
    const uploaded = await page.evaluate(async (project) => {
        const form = new FormData();
        for (const [i, name] of ['a.png', 'b.png', 'c.png', 'd.png'].entries()) {
            const canvas = Object.assign(document.createElement('canvas'), { width: 320, height: 240 });
            const g = canvas.getContext('2d');
            g.fillStyle = ['#e5e7eb', '#dbeafe', '#dcfce7', '#fef3c7'][i];
            g.fillRect(0, 0, 320, 240);
            g.fillStyle = '#c33';
            g.fillRect(40 + 25 * i, 50, 120, 120);
            form.append('files', await new Promise((done) => canvas.toBlob(done, 'image/png')), name);
        }
        const r = await fetch(`/api/v1/projects/${project}/images`, { method: 'POST', body: form });
        return r.status;
    }, PROJECT);
    step('four images are imported', uploaded === 200 || uploaded === 201, String(uploaded));
    const schema = (await call(page, 'GET', `/projects/${PROJECT}/schema`)).body;
    schema.fields = [
        { key: 'tags', type: 'multi', options: ['day', 'night'], group: 'Tags' },
        { key: 'flags', type: 'multi', options: ['x', 'y'], group: 'Tags' },
        { key: 'rating', type: 'rating', min: 1, max: 5 },
        { key: 'mood', type: 'choice', options: ['good', 'bad'] },
        { key: 'capture_date', type: 'date' },
    ];
    schema.columns = [
        { key: 'rating', name: 'Rating', source: { type: 'field', field: 'rating' }, format: 'number',
          sortable: true, filterable: true, show_in_grid: true },
    ];
    const schemaSaved = await call(page, 'PUT', `/projects/${PROJECT}/schema`, { document: schema, confirm: true });
    step('item fields, tags and a custom column are added', schemaSaved.status === 200, String(schemaSaved.status));
    const items = (await call(page, 'GET', `/projects/${PROJECT}/images/page?limit=20`)).body.items
        .slice().sort((a, b) => a.id - b.id);
    const byName = Object.fromEntries(items.map((item) => [item.filename, item]));
    await call(page, 'PUT', `/projects/${PROJECT}/images/a.png/annotations`, {
        annotations: [{ label: 'car', bbox: [20, 20, 60, 60] }],
    });
    await call(page, 'PUT', `/projects/${PROJECT}/images/b.png/predictions`, {
        predictions: [{ label: 'car', bbox: [20, 20, 60, 60], confidence: 0.8 }, { label: 'dog', bbox: [10, 10, 30, 30], confidence: 0.4 }],
        origin: 'model:demo',
    });
    await call(page, 'PUT', `/projects/${PROJECT}/images/c.png/annotations`, {
        annotations: [{ label: 'dog', bbox: [20, 20, 60, 60] }],
    });
    await call(page, 'PUT', `/projects/${PROJECT}/items/${byName['a.png'].id}/response?set=0`, {
        values: { tags: ['day'], rating: 4, mood: 'good', capture_date: '2026-12-10' },
    });
    await call(page, 'PUT', `/projects/${PROJECT}/items/${byName['b.png'].id}/response?set=0`, {
        values: { tags: ['night'], rating: 1, mood: 'bad', capture_date: '2020-01-01' },
    });
    await call(page, 'PUT', `/projects/${PROJECT}/items/${byName['c.png'].id}/response?set=0`, {
        values: { tags: ['day'], rating: 5, mood: 'good', capture_date: '2026-12-12' },
    });
    await call(page, 'PUT', `/projects/${PROJECT}/items/${byName['d.png'].id}/response?set=0`, {
        values: { tags: ['day'], rating: 2, mood: 'bad', capture_date: '2026-12-11' },
    });
    await call(page, 'PATCH', `/projects/${PROJECT}/items/${byName['b.png'].id}/meta`, {
        meta: { site: 'north' },
    });

    // ------------------------------------------------------- filter builder
    await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
    await page.click('#list-toggle-btn');
    await eventually(() => page.locator('#image-grid .vb-cell').count(), (n) => n === 4);
    await page.click('#filter-btn');
    await page.locator('#filter-panel').waitFor({ state: 'visible' });
    let rule = await addRule('Class');
    await pickSelect(rule, 2, 'car');
    // Add a nested OR group: tag night OR item field rating >= 5.
    await page.locator('#filter-panel .vb-fb__group-head button', { hasText: '+ Group' }).first().click();
    const nested = page.locator('#filter-panel .vb-fb__group--nested').last();
    await nested.locator('.vb-fb__add').click();
    await pickSelect(nested.locator('.vb-fb__rule').last(), 0, 'Tag');
    await nested.locator('.vb-fb__rule').last().locator('input.vf-input').fill('night');
    await nested.locator('.vb-fb__add').click();
    const ratingRule = nested.locator('.vb-fb__rule').last();
    await pickSelect(ratingRule, 0, 'Item field');
    await pickSelect(ratingRule, 2, 'rating');
    await pickSelect(ratingRule, 1, '≥');
    await ratingRule.locator('input.vf-input').fill('5');
    await snap('filter-builder', page.locator('#filter-panel'));
    await axe('the filter builder', '#filter-panel');
    await applyFilter();
    const matching = await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '1');
    step('class car AND (tag night OR rating >= 5) filters to one image', matching.trim() === '1', matching);
    const chips = await readText('#rule-chips');
    step('filter chips describe the applied rules', chips.includes('Class') && chips.includes('Tag'), chips);
    step('the rules are written to the URL', page.url().includes('filter=') && page.url().includes('night'), page.url().slice(-80));
    // Reload from the URL restores the rules and the result.
    await page.reload({ waitUntil: 'networkidle' });
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '1');
    step('reloading the URL keeps the filtered result',
        (await readText('#rule-chips')).includes('Tag') && (await readText('[data-count="matching"]')).trim() === '1');
    // Removing the nested group chip leaves class car (two images: a human, b predicted).
    await page.locator('#rule-chips .vb-rule-chip button').last().click();
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '2');
    step('removing a chip updates the grid and the URL',
        (await page.locator('#rule-chips .vb-rule-chip').count()) === 1
        && !page.url().includes('night') && page.url().includes('car'),
        String(await page.locator('#rule-chips .vb-rule-chip').count()));
    await page.locator('#rule-chips .vb-rule-chip button').first().click();
    await eventually(() => page.locator('#rule-chips .vb-rule-chip').count(), (n) => n === 0);
    step('clearing the chips restores every image',
        await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '4') === '4');
    // Add a single rule through the builder again and check saved-view persistence.
    await page.click('#filter-btn');
    rule = await addRule('Class');
    await pickSelect(rule, 2, 'dog');
    await applyFilter();
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '2');
    step('a class rule matches the human and predicted dog', (await readText('[data-count="matching"]')).trim() === '2');
    await page.waitForTimeout(700); // the view saves after a short pause
    const savedView = (await call(page, 'GET', `/projects/${PROJECT}/grid-view`)).body;
    step('the filter tree is saved in the person\'s grid view',
        savedView.filter && JSON.stringify(savedView.filter).includes('dog'), JSON.stringify(savedView.filter).slice(0, 100));
    await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '2');
    step('reopening the project without a URL filter restores the saved view',
        (await readText('#rule-chips')).includes('Class'), await readText('#rule-chips'));
    await page.locator('#rule-chips .vb-rule-chip button').first().click();
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '4');

    // ------------------------------------------------------------ sort menu
    const orderTrigger = page.locator('#image-order').locator('xpath=..').locator('.vf-sel__btn');
    await orderTrigger.click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: 'Updated: newest first' }).click();
    const sortedByApi = (await call(page, 'GET', `/projects/${PROJECT}/images/page?limit=20&order=-updated`)).body.items;
    const firstCell = await eventually(() => page.locator('#image-grid .vb-cell').first().getAttribute('data-tip'),
        (name) => name === sortedByApi[0].filename);
    step('sorting by updated newest first reorders the grid', firstCell === sortedByApi[0].filename, String(firstCell));
    // A base order (Name Z-A) is written to the URL and the saved view too.
    await orderTrigger.click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: 'Name Z' }).click();
    await eventually(() => page.locator('#image-grid .vb-cell').first().getAttribute('data-tip'), (name) => name === 'd.png');
    step('a base sort order is written to the URL', page.url().includes('sort=-name'), page.url().slice(-50));
    await page.waitForTimeout(700); // the cleared filter and saved sort settle

    // ------------------------------------------------------- bulk actions
    await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
    await eventually(() => page.locator('#image-grid .vb-cell:not([hidden])').count(), (n) => n === 4);
    const restoredSort = await eventually(
        () => page.locator('#image-grid .vb-cell').first().getAttribute('data-tip'),
        (name) => name === 'd.png',
    );
    step('reopening the project restores the saved base sort', restoredSort === 'd.png', String(restoredSort));
    await page.click('#bulk-btn');
    await page.locator('#bulk-panel').waitFor({ state: 'visible' });
    await pickSelect(page.locator('#bulk-panel'), 0, 'Set split');
    await page.locator('#bulk-panel input[aria-label="Split name"]').fill('val');
    await page.mouse.move(8, 8);
    await snap('bulk-actions', page.locator('#bulk-panel'));
    await axe('the bulk actions panel', '#bulk-panel');
    await page.locator('#bulk-panel button', { hasText: 'Run' }).click();
    await page.locator('.vf-note__title', { hasText: 'set to val' }).waitFor({ timeout: 15000 });
    const splitItems = (await call(page, 'GET', `/projects/${PROJECT}/images/page?limit=20`)).body.items;
    step('a bulk split on all matching images sets every image',
        splitItems.length === 4 && splitItems.every((item) => item.split === 'val'), splitItems.map((i) => i.split).join(','));
    await snap('bulk-job-card', page.locator('.vf-tray'));

    await page.click('#bulk-btn');
    await page.locator('#bulk-panel').waitFor({ state: 'visible' });
    await pickSelect(page.locator('#bulk-panel'), 0, 'Tag');
    await page.waitForTimeout(300);
    const tagPanel = page.locator('#bulk-panel');
    // Field, tag value, change selects: choose flags for the field.
    await pickSelect(tagPanel, 1, 'flags');
    await tagPanel.locator('input[aria-label="Tag value"]').fill('x');
    await tagPanel.locator('button', { hasText: 'Run' }).click();
    await page.locator('.vf-note__title', { hasText: 'images tagged' }).waitFor({ timeout: 15000 });
    const responses = [];
    for (const item of splitItems) {
        responses.push((await call(page, 'GET', `/projects/${PROJECT}/items/${item.id}/response?set=0`)).body);
    }
    step('a bulk tag on all matching images sets the item field',
        responses.every((r) => (r.values?.flags ?? []).includes('x')), JSON.stringify(responses.map((r) => r.values?.flags)));
    await page.locator('.vf-note__x').first().click({ timeout: 1000 }).catch(() => {}); // it may be gone by itself

    // --------------------------------------------------------- time tracking
    await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
    await eventually(() => page.locator('#image-grid .vb-cell:not([hidden])').count(), (n) => n === 4);
    await page.locator('#image-grid .vb-cell', { hasText: 'a.png' }).click();
    await page.waitForSelector('#annotation-view:not(.hide)');
    const canvas = await page.locator('#labeling-canvas').boundingBox();
    const started = Date.now();
    while (Date.now() - started < 2400) {
        await page.mouse.move(canvas.x + 40 + (Date.now() % 80), canvas.y + 60, { steps: 2 });
        await page.waitForTimeout(200);
    }
    await page.click('#viewport-btn-annotation');
    // The browser's own day and zone, as the page sends them.
    const { today, zone } = await page.evaluate(() => {
        const now = new Date();
        const two = (n) => String(n).padStart(2, '0');
        return {
            today: `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`,
            zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
        };
    });
    const analyticsTime = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/analytics?from=${today}&to=${today}&tz=${encodeURIComponent(zone)}`)).body,
        (body) => (body?.totals?.time_seconds ?? 0) >= 1 && body.people.some((p) => p.time_seconds >= 1));
    step('the editor reports active time for the image visit',
        analyticsTime.totals.time_seconds >= 1 && analyticsTime.people.some((p) => p.username === 'pwuser' && p.time_seconds >= 1),
        String(analyticsTime?.totals?.time_seconds));

    // ------------------------------------------------------- analytics page
    await page.goto(`${BASE}/projects/${PROJECT}/analytics`, { waitUntil: 'networkidle' });
    await page.locator('#an-people-body tr').first().waitFor();
    const peopleText = await page.locator('#an-people-table').innerText();
    step('the Analytics page shows per-person rows and summary tiles',
        peopleText.includes('pwuser') && (await page.locator('.an-kpi').count()) >= 6, peopleText.split('\n').slice(0, 3).join(' '));
    await page.mouse.move(8, 8);
    await snap('analytics-people');
    await axe('the Analytics page', '.an-page');
    // Keyboard-only tabs: ArrowRight moves to By day.
    await page.locator('#an-tab-people').focus();
    await page.keyboard.press('ArrowRight');
    step('the tabs switch by keyboard and show the per-day table',
        await page.locator('#an-panel-days').isVisible() && (await page.locator('#an-tab-days').getAttribute('aria-selected')) === 'true'
        && (await page.locator('#an-days-body tr').count()) >= 1);
    const dayText = await page.locator('#an-days-table').innerText();
    step('the By day table has today\'s throughput', dayText.includes(today), dayText.split('\n').slice(0, 3).join(' '));
    await snap('analytics-days');
    // Date range picker works.
    await page.locator('#an-range .vf-sel__btn').click();
    await page.locator('.vf-date__pop button', { hasText: 'Today' }).click();
    await eventually(() => readText('#an-feedback'), (text) => text.startsWith(`${today} to ${today}`));
    const feedback = await readText('#an-feedback');
    step('the W4 date range picker narrows the period, in the browser\'s time zone',
        feedback.startsWith(`${today} to ${today}`) && feedback.includes(zone), feedback);
    step('today has the images annotated today', await page.locator('#an-days-body tr').count() === 1
        && Number(await page.locator('#an-days-body tr td').first().textContent()) >= 1,
        await page.locator('#an-days-body').innerText());
    const [download] = await Promise.all([page.waitForEvent('download'), page.click('#an-export')]);
    step('Export CSV downloads the analytics file', download.suggestedFilename().endsWith('_analytics.csv'), download.suggestedFilename());

    // --------------------------------------------------------- admin usage
    await page.goto(`${BASE}/admin/usage`, { waitUntil: 'networkidle' });
    const usageText = await eventually(() => page.locator('.adm-panel').allInnerTexts(), (texts) => texts.join(' ').includes('Active time'));
    const joinedUsage = usageText.join(' ').toLowerCase();
    step('the admin Usage page adds active time and accuracy',
        joinedUsage.includes('active time') && joinedUsage.includes('accuracy') && joinedUsage.includes('active'),
        joinedUsage.replace(/\s+/g, ' ').slice(0, 160));
    await snap('admin-usage');
    await axe('the admin Usage page', '.adm-main');

    // ------------------------------------------------------- bulk delete
    await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
    await eventually(() => page.locator('#image-grid .vb-cell:not([hidden])').count(), (n) => n === 4);
    await page.locator('#image-grid .vb-cell', { hasText: 'd.png' }).locator('.vb-check').check();
    await page.click('#bulk-btn');
    await page.locator('#bulk-panel').waitFor({ state: 'visible' });
    await pickSelect(page.locator('#bulk-panel'), 0, 'Delete images');
    await page.locator('#bulk-panel button', { hasText: 'Run' }).click();
    const dialog = page.locator('dialog.vf-dialog[open]');
    await dialog.waitFor();
    step('bulk delete asks with the VisioFirm dialog', (await dialog.innerText()).includes('Delete 1 image'));
    await dialog.locator('button[type="submit"]').click();
    await page.locator('.vf-note__title', { hasText: 'Deleted 1 image' }).waitFor({ timeout: 15000 });
    await eventually(() => page.locator('#image-grid .vb-cell:not([hidden])').count(), (n) => n === 3);
    step('bulk delete removes the selected image as a job', (await page.locator('#image-grid .vb-cell:not([hidden])').count()) === 3);

} catch (error) {
    step('ran without throwing', false, error.message.split('\n').slice(0, 4).join(' | '));
}

console.log('\n--- problems ---\n' + (problems.join('\n') || '  none'));
console.log(`\nRESULT: ${passed} passed, ${failed} failed, ${problems.length} problems`);
await browser.close();
process.exit(failed || problems.length ? 1 : 0);
