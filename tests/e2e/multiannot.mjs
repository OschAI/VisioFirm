/**
 * Several annotators per image, end to end in a real browser: the image
 * browser's columns, the editor's tabs, blind mode, Compare and its merge
 * into Final, and the comments panel.
 *
 * Expects `tests/e2e/serve.py` running, with accounts `pwuser` and `mate`
 * (password `pw-secret`). Names are unique per run, so it can be re-run
 * against a live server. Any console error, page error or failed request
 * fails the run.
 */

import { launch, settled } from './waits.mjs';
const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const RUN = Date.now().toString(36);
const PROJECT = `Pairs${RUN}`;

const problems = [];
const steps = [];
function step(name, ok, detail = '') {
    steps.push(ok);
    console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name.padEnd(58)} ${detail}`);
}

const browser = await launch();

async function login(username) {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
    page.on('console', (m) => { if (m.type() === 'error') problems.push(`${username} console: ${m.text()}`); });
    page.on('pageerror', (e) => problems.push(`${username} page error: ${e.message}`));
    // Blind mode answers 404 for a pass you may not see yet: that refusal is the point.
    page.on('response', (r) => {
        if (r.status() >= 400 && !r.url().includes('/sets/')) problems.push(`${username} ${r.status()} ${r.url().replace(BASE, '')}`);
    });
    await page.goto(`${BASE}/auth/login`);
    await page.fill('input[name="identifier"]', username);
    await page.fill('input[name="password"]', 'pw-secret');
    await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);
    return page;
}

/** Call the API from the page, as the signed-in person; returns the JSON body. */
const call = (page, method, path, json) => page.evaluate(async ([m, p, body]) => {
    const r = await fetch(`/api/v1${p}`, {
        method: m, headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    return r.status === 204 ? null : r.json();
}, [method, path, json]);

const box = (label, x) => ({ label, bbox: [x, 120, 160, 160] });

try {
    // ------------------------------------------------------------ the setup
    const owner = await login('pwuser');
    const org = (await call(owner, 'POST', '/orgs', { name: `Pair Lab ${RUN}` })).slug;
    await call(owner, 'PUT', `/orgs/${org}/members`, { username: 'mate', role: 'editor' });
    await call(owner, 'POST', '/projects', {
        name: PROJECT, setup_type: 'Bounding Box', classes: ['circle', 'square'], upload_id: null, target_fps: 5, org,
    });
    // Two images, drawn in the page: a project needs no files on disk.
    await owner.evaluate(async (project) => {
        const form = new FormData();
        for (const name of ['one.png', 'two.png']) {
            const canvas = Object.assign(document.createElement('canvas'), { width: 640, height: 480 });
            const g = canvas.getContext('2d');
            g.fillStyle = name === 'one.png' ? '#ddd' : '#cce';
            g.fillRect(0, 0, 640, 480);
            g.fillStyle = '#c33';
            g.fillRect(100, 120, 160, 160);
            form.append('files', await new Promise((done) => canvas.toBlob(done, 'image/png')), name);
        }
        await fetch(`/api/v1/projects/${project}/images`, { method: 'POST', body: form });
    }, PROJECT);

    // Mate's pass on one.png, submitted; and the owner's started on two.png.
    const mate = await login('mate');
    const mateSet = await call(mate, 'POST', `/projects/${PROJECT}/images/one.png/sets`, { start: 'blank' });
    await call(mate, 'PUT', `/projects/${PROJECT}/sets/${mateSet.id}/annotations`,
               { annotations: [box('square', 104)], submit: true });
    const ownersTwo = await call(owner, 'POST', `/projects/${PROJECT}/images/two.png/sets`, { start: 'blank' });
    await call(owner, 'PUT', `/projects/${PROJECT}/sets/${ownersTwo.id}/annotations`,
               { annotations: [box('circle', 100)], submit: true });

    // ------------------------------------------------------------ blind mode
    const mateSees = await call(mate, 'GET', `/projects/${PROJECT}/images/two.png/sets`);
    step('blind mode hides a pass until you submit yours',
        mateSees.blind === true && mateSees.sets.every((s) => s.hidden), JSON.stringify(mateSees.sets.map((s) => s.hidden)));

    // --------------------------------------------------- the browser's columns
    await owner.goto(`${BASE}/annotation/${PROJECT}`);
    await owner.click('#list-toggle-btn');
    await owner.waitForSelector('#image-grid-head');
    await settled(owner);
    const head = () => owner.locator('#image-grid-head > *').allTextContents();
    step('the list has the default columns that some image has a value for',
        (await head()).join('|') === '#|Image|Filename|Status|Stage|Annotators', (await head()).join('|'));
    step('the Annotators column lists who annotated',
        await owner.locator('.vb-cell .vb-annotator').nth(1).waitFor().then(() => true, () => false));
    await owner.click('#columns-btn');
    await owner.check('#columns-list input[data-key="agreement_ai"]');
    await owner.waitForFunction(() => document.getElementById('image-grid-head').textContent.includes('Agreement incl. AI'));
    const shown = await head();
    step('a column shown from the menu joins the header, and those chosen stay without a value',
        ['Annotators', 'Pre-annotator', 'Agreement', 'Agreement incl. AI'].every((one) => shown.includes(one)), (await head()).join('|'));
    await owner.setViewportSize({ width: 900, height: 700 });
    const left = () => owner.locator('#image-grid .vb-f[data-col="filename"]').first().evaluate((cell) => {
        const list = document.getElementById('image-grid');
        return Math.round(cell.getBoundingClientRect().left - list.getBoundingClientRect().left);
    });
    const before = await left();
    await owner.locator('#image-grid').evaluate((list) => { list.scrollLeft = list.scrollWidth; });
    await settled(owner);
    step('the filename stays in sight while the list scrolls sideways', before > 0 && await left() === 0, `${before}, ${await left()}`);
    await owner.setViewportSize({ width: 1440, height: 900 });
    await settled(owner);
    const saved = await call(owner, 'GET', `/projects/${PROJECT}/grid-view`);
    step('the choice of columns is saved for you', saved.columns.includes('agreement_ai'), saved.columns.join(','));

    step('the list header stays put while the list scrolls',
        await owner.evaluate(() => getComputedStyle(document.getElementById('image-grid-head')).position === 'sticky'));

    await owner.click('#grid-toggle-btn');
    await owner.click('#columns-btn');
    await owner.click('#per-row-more');
    await settled(owner);
    const perRow = (await call(owner, 'GET', `/projects/${PROJECT}/grid-view`)).per_row;
    step('cards per row are saved too', Number.isInteger(perRow) && perRow >= 2, String(perRow));
    await owner.reload();
    await settled(owner);
    const [card, last] = await owner.locator('#image-grid .vb-cell').first().evaluate((cell) => [
        cell.getBoundingClientRect().bottom,
        Math.max(...[...cell.querySelectorAll('.vb-f:not([hidden])')].map((field) => field.getBoundingClientRect().bottom)),
    ]);
    step('a card ends where the fields of the fullest do', card - last >= 0 && card - last < 40, `${Math.round(card - last)} px`);
    step('cards show the chosen fields',
        (await owner.locator('#image-grid .vb-cell').first().locator('.vb-f[data-col="agreement_ai"]').count()) === 1);

    // ------------------------------------------------------------- the tabs
    await owner.locator('#image-grid .vb-cell').first().click();
    await owner.waitForSelector('#annotation-tabs .ma-tab');
    await settled(owner);
    const tabs = async () => (await owner.locator('#annotation-tabs .ma-tab').allTextContents()).map((t) => t.trim());
    step('the editor has Compare, Final, yours and Mate\'s tabs',
        (await tabs()).join('|') === 'Compare|Final|+ My annotation|Mate Testersubmitted', (await tabs()).join('|'));

    await owner.locator('#annotation-tabs .ma-tab', { hasText: 'Mate Tester' }).click();
    await settled(owner);
    step('someone else\'s pass is read-only', await owner.locator('#annotation-view.is-readonly').count() === 1 && await owner.locator('#approve-btn').isHidden());

    await owner.locator('#annotation-tabs .ma-tab', { hasText: 'My annotation' }).click();
    await settled(owner);
    await owner.locator('#approve-btn', { hasText: /^Submit$/ }).waitFor();
    const canvas = await owner.locator('#labeling-canvas').boundingBox();
    await owner.mouse.move(canvas.x + canvas.width * 0.3, canvas.y + canvas.height * 0.35);
    await owner.mouse.down();
    await owner.mouse.move(canvas.x + canvas.width * 0.45, canvas.y + canvas.height * 0.6, { steps: 8 });
    await owner.mouse.up();
    await owner.click('#approve-btn');
    await owner.waitForFunction(() => [...document.querySelectorAll('#annotation-tabs .ma-tab')]
        .some((t) => t.textContent.startsWith('Mine') && t.textContent.includes('submitted')));
    step('Submit marks your pass submitted', true);

    // --------------------------------------------------------------- Compare
    await owner.locator('#annotation-tabs .ma-tab', { hasText: 'Compare' }).click();
    await owner.waitForSelector('#compare-panel:not([hidden]) .ma-compare__table tbody tr');
    await settled(owner);
    const rows = await owner.locator('.ma-compare__table tbody tr').count();
    const bar = await owner.locator('.ma-compare__bar').textContent();
    step('Compare lists the matched objects', rows >= 1, `${rows} rows`);
    step('Compare shows the agreement', /Agreement \d+%/.test(bar), bar.trim().slice(0, 40));
    step('nothing is drawn in Compare, so no class is offered', await owner.locator('.class-selector').isHidden());
    // Drawn by one of two people, an object is dropped by default: keep them all.
    const choices = owner.locator('.ma-compare__table select');
    for (let i = 0; i < await choices.count(); i++) {
        await choices.nth(i).selectOption({ index: 1 });
    }
    step('Approve final counts what is kept',
        (await owner.locator('#compare-approve').textContent()) === `Approve final (${rows})`);
    await owner.click('#compare-approve');
    await owner.waitForFunction(() => document.querySelector('#annotation-tabs .ma-tab.is-active')?.textContent === 'Final');
    const final = await call(owner, 'GET', `/projects/${PROJECT}/images/one.png/annotations`);
    step('Approve final writes the merge as the final annotation', final.annotations.length >= 1 && final.reviewed,
        `${final.annotations.length} objects`);

    // -------------------------------------------------------------- comments
    await owner.click('.ma-rail-btn[data-pane="comments"]');
    await owner.fill('#comment-body', 'Is this a square? @mate');
    await owner.click('#comment-form button[type="submit"]');
    await settled(owner);
    step('a comment appears with its mention picked out',
        (await owner.locator('#comment-list .ma-mention').textContent()) === '@mate');
    step('the rail counts the open thread', (await owner.locator('#comments-badge').textContent()) === '1');
    const asked = await call(mate, 'GET', `/projects/${PROJECT}/comments?mentions=me`);
    step('the person mentioned finds it', asked.length === 1 && asked[0].image === 'one.png');
    await owner.locator('#comment-list .ma-link', { hasText: 'Resolve' }).click();
    await settled(owner);
    step('Resolve tucks the thread away',
        (await owner.locator('#comment-list .ma-resolved summary').textContent()) === 'Resolved (1)');
    await owner.keyboard.press(']');
    step('] folds the panel', await owner.locator('#side-panel').evaluate((p) => p.classList.contains('is-folded')));
    await owner.keyboard.press(']');

    // ------------------------------------------------------ the project setting
    await owner.goto(`${BASE}/projects/${PROJECT}/settings`);
    await owner.locator('#annotators-form .vf-switch').click();
    await owner.locator('#annotators-feedback', { hasText: 'Saved' }).waitFor();
    const settings = await call(owner, 'GET', `/projects/${PROJECT}/settings`);
    step('blind mode can be turned off in the project settings', settings.annotators.blind === false);
} catch (error) {
    step('ran without throwing', false, error.message.split('\n')[0]);
}

console.log('\n--- problems ---\n' + (problems.join('\n') || '  none'));
const failed = steps.filter((ok) => !ok).length;
console.log(`\nRESULT: ${steps.length - failed}/${steps.length} steps passed, ${problems.length} problems`);
await browser.close();
process.exit(failed || problems.length ? 1 : 0);
