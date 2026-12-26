/**
 * What a list says while it has nothing to show, on the pages around the
 * editors: that it loads, that it could not be loaded, or that it is empty.
 * And the way of a new person, from a project just made to its export.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { BASE, RUN, axe, call, finish, login, problems, session, step } from './keyboard-lib.mjs';
import { sharedProject } from './late-lib.mjs';
import { openShapes } from './shapes-lib.mjs';
import { eventually, hold, settled, visit } from './waits.mjs';

const page = await login('pwuser');
const FAILED = { status: 500, contentType: 'application/json', body: '{"error":{"code":"internal_error","message":"Not now."}}' };
const forgive = (text) => problems.splice(0, problems.length, ...problems.filter((problem) => !problem.includes(text)));
const project = await sharedProject(page, 'Lists', ['a.png']);
const at = `/projects/${encodeURIComponent(project)}`;

/** Each list: its page, its request, the part of the page that speaks for it, and what it says. */
const LISTS = [
    [`${at}/runs`, /\/runs\?/, '#runs-card', 'the model runs'],
    [`${at}/runs`, /\/evaluations\?/, '#evaluations-card', 'the saved evaluations'],
    [`${at}/settings`, /\/tasks(\?|$)/, '#tasks', 'the tasks'],
    [`${at}/settings`, /\/schema$/, '#tasks', 'the (fields|schema)'],
    [`${at}/settings`, /\/schema\/versions/, '#tasks', 'the versions'],
    ['/projects/new', /\/templates$/, '#template-rows', 'the templates'],
    ['/settings/security', /\/passkeys$/, '[aria-labelledby="passkeys-title"]', 'your passkeys'],
    ['/settings/security', /\/sessions$/, '[aria-labelledby="sessions-title"]', 'your sessions'],
    ['/settings/security', /\/tokens$/, '#tokens', 'your access tokens'],
    ['/settings/assistant', /\/agent\/providers$/, '#providers-list, #providers-feedback', 'your endpoints'],
    [`${at}/settings`, /\/webhooks\/events$/, '#webhooks', '(the )?webhooks'],
    ['/admin/audit', /\/admin\/audit\?/, '#admin-main', 'the audit log'],
];
/** What a part of the page says, in its closed parts too. */
const words = async (place) => (await page.locator(place).allTextContents()).join(' ');

await session('every list says that it loads', async () => {
    for (const [path, request, place, what] of LISTS) {
        const answer = await hold(page, request);
        await page.goto(`${BASE}${path}`);
        await answer.asked;
        const loads = new RegExp(`Loading ${what}`, 'i');
        step(`${path}: loading ${what}`, loads.test(await eventually(() => words(place), (text) => loads.test(text))));
        await answer.release();
        step(`${path}: and no longer`, !loads.test(await eventually(() => words(place), (text) => !loads.test(text))));
    }
});

await session('every list says that it failed', async () => {
    for (const [path, request, place, what] of LISTS) {
        await page.route(request, (route) => route.fulfill(FAILED));
        await visit(page, `${BASE}${path}`);
        const failed = new RegExp(`Could not (load|read) ${what}`, 'i');
        step(`${path}: ${what} could not be read`, failed.test(await eventually(() => words(place), (text) => failed.test(text))), await words(place));
        await page.unroute(request);
        await page.locator(`${place} details:not([open])`).evaluateAll((all) => { for (const one of all) one.open = true; });
        await page.locator(place).getByRole('button', { name: /Retry|Try again/ }).first().click();
        step(`${path}: tried again, they are`, !failed.test(await eventually(() => words(place), (text) => !failed.test(text))));
    }
    await page.route(/\/orgs$/, (route) => route.fulfill(FAILED));
    await visit(page, `${BASE}/settings/account`);
    const again = page.locator('#vf-workspace button', { hasText: 'Workspaces not loaded' });
    step('the workspaces that could not be read are told of in the top bar', await eventually(() => again.count()) === 1);
    await page.unroute(/\/orgs$/);
    await again.click();
    step('and are there, tried again', await eventually(() => page.locator('#vf-workspace [role="menu"]').count()) === 1);
    forgive('500');
    forgive('Could not load');
    // So many failures on purpose are more than the server takes reports of.
    forgive('429');
});

await session('from a new project to its export', async () => {
    const name = `First ${RUN}`;
    const picture = await page.evaluate(() => Object.assign(document.createElement('canvas'), { width: 64, height: 48 }).toDataURL());
    await page.setViewportSize({ width: 1024, height: 700 });
    await visit(page, `${BASE}/projects/new`);
    await page.fill('#project-name', name);
    await page.fill('#class-names', 'car');
    await page.locator('#create-zone input[data-files]').setInputFiles([{ name: 'a.png', mimeType: 'image/png', buffer: Buffer.from(picture.split(',')[1], 'base64') }]);
    await eventually(() => page.locator('#create-btn').isEnabled());
    await Promise.all([page.waitForURL(/\/annotation\//), page.click('#create-btn')]);
    await settled(page);
    step('a project just made opens, with its picture', await eventually(() => page.locator('#image-grid .vb-cell[data-tip="a.png"]').count()) === 1);
    const tops = await page.locator('.vb-toolbar > *:visible').evaluateAll((all) => all.map((one) => one.getBoundingClientRect()).map(({ top, height }) => top + height / 2));
    step('what one does with the pictures is in one row at 1024 px', Math.max(...tops) - Math.min(...tops) < 12, tops.join());
    await page.click('#export-btn');
    const pick = page.locator('#export-pick');
    step('the export says to pick a format', await pick.isVisible() && await page.locator('#next-export-button').isDisabled());
    await axe(page, 'the export dialog', '#export-modal');
    await page.locator('.format-card').first().click();
    step('and goes on with one', await pick.isHidden() && await page.locator('#next-export-button').isEnabled());
    for (const path of [`${at}/analytics`, '/admin/users', '/admin/incidents']) {
        await visit(page, `${BASE}${path}`);
        const cut = await page.locator('.vf-table-wrap:visible, .adm-table:visible').evaluateAll((all) => all.map((one) => one.scrollWidth - one.clientWidth).filter((more) => more > 1));
        step(`${path}: no column is cut off at 1024 px`, cut.length === 0, cut.join());
    }
    await page.setViewportSize({ width: 1440, height: 900 });
});

await session('one row of tools, and one Tab stop of many', async () => {
    const { slug } = await call(page, 'POST', '/orgs', { name: `Row ${RUN}` });
    const project = await openShapes(page, 'Row', 'Bounding Box', [], ['car'], 2, { org: slug });
    for (const width of [1024, 1100, 1120, 1180, 1220, 1280, 1361, 1440]) {
        await page.setViewportSize({ width, height: 800 });
        await visit(page, `${BASE}/annotation/${project}`);
        const tops = await page.locator('.vb-toolbar :is(button, a.vf-btn):visible').evaluateAll((all) => all.map((one) => one.getBoundingClientRect()).map(({ top, height }) => Math.round(top + height / 2)));
        const out = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        step(`the tools of a shared project are one row at ${width} px`, Math.max(...tops) - Math.min(...tops) <= 2 && out <= 0, `${[...new Set(tops)]} ${out}`);
    }
    await visit(page, `${BASE}/projects/new`);
    await page.locator('#task-list .np-row').first().waitFor();
    const stops = (host) => page.locator(`${host} button`).evaluateAll((all) => all.filter(({ tabIndex, disabled }) => tabIndex === 0 && !disabled).length);
    const [types, templates] = [await stops('#task-list'), await eventually(() => stops('#template-rows'), (count) => count === 1)];
    step('the types and the templates are one Tab stop each', types === 1 && templates === 1, `${types} ${templates}`);
    const at = () => page.evaluate(() => document.activeElement.textContent.trim());
    await page.locator('#template-rows button[tabindex="0"]').focus();
    const first = await at();
    await page.keyboard.press('ArrowRight');
    step('the arrow keys go on to the next template', await at() !== first && await page.locator('#template-rows button:focus').count() === 1, await at());

    await page.locator('#task-list .np-row').first().click();
    await page.locator('.class-tags button[tabindex="0"]').focus();
    const begun = await at();
    await page.keyboard.press('ArrowRight');
    const next = await at();
    await page.keyboard.press('Enter');
    step('a suggested class is taken by keyboard, and the focus stays on it', next !== begun && await at() === next
        && (await page.inputValue('#class-names')).includes(next), `${begun} ${next} ${await at()}`);
    step('and they are one Tab stop still', await stops('.class-tags') === 1);
});

await finish();
