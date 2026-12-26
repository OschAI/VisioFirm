/**
 * The admin console and the webhooks while their requests take their time, or
 * fail: a list follows what was made, a form opened since stays, what is
 * typed is kept, and what fails is said, with a way to try it again.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { BASE, RUN, call, finish, login, problems, session, step } from './keyboard-lib.mjs';
import { eventually, hold, visit } from './waits.mjs';

const page = await login('pwuser');
const FAILED = { status: 500, contentType: 'application/json', body: '{"error":{"code":"internal_error","message":"Not now."}}' };
const forgive = (text) => problems.splice(0, problems.length, ...problems.filter((problem) => !problem.includes(text)));
const open = (path) => visit(page, `${BASE}${path}`);
const main = page.locator('#admin-main');

await session('reports that cannot be read', async () => {
    for (const [section, label, value] of [['usage', 'Period', '7'], ['audit', 'Channel', 'web']]) {
        await open(`/admin/${section}`);
        await main.locator('table').waitFor();
        const pattern = new RegExp(`/admin/${section}\\?`);
        await page.route(pattern, (route) => route.fulfill(FAILED));
        await main.locator(`select[aria-label="${label}"]`).selectOption(value);
        const again = main.getByRole('button', { name: 'Try again' });
        step(`${section}: it says so, and the rows of before are gone`, await eventually(() => again.count()) === 1 && await main.locator('table').count() === 0);
        await page.unroute(pattern);
        await again.click();
        step(`${section}: and trying again reads it`, await eventually(() => main.locator('table').count()) === 1);
    }
    forgive('500');
});

await session('an admin token', async () => {
    await open('/admin/access');
    const name = `nightly ${RUN}`;
    await main.getByLabel('Token name').fill(name);
    await main.getByRole('button', { name: 'Create admin token' }).evaluate((button) => { button.click(); button.click(); });
    await main.locator('.adm-secret').waitFor();
    step('it is in the list as soon as it is made', await eventually(() => main.locator('table', { hasText: name }).count()) === 1);
    step('and its secret stays in view', (await main.locator('.adm-secret').inputValue()).startsWith('vf'));
    step('pressed twice, one is made', (await call(page, 'GET', '/admin/tokens')).filter((token) => token.name === name).length === 1);
});

await session('a search typed while its results come', async () => {
    await open('/admin/incidents');
    const search = main.locator('.inc-search');
    const listing = await hold(page, /\/admin\/incidents\?/, { times: 1 });
    await search.focus();
    await page.keyboard.type('e2e');
    await listing.asked;
    await search.evaluate((field) => { field.dataset.before = ''; });
    await page.keyboard.type('-sa');
    const released = listing.release();
    await main.locator('.inc-search:not([data-before])').waitFor();
    await page.keyboard.type('ve');
    await released;
    const typed = await search.inputValue();
    step('every letter of it stays', typed === 'e2e-save', typed);
});

await session('copying on a page without https', async () => {
    await page.addInitScript(() => { Object.defineProperty(navigator, 'clipboard', { value: undefined }); });
    await open('/admin/incidents');
    await main.locator('.inc-detail .inc-ref').first().click();
    step('a reference is copied', await eventually(() => main.locator('.inc-ref.is-copied').count()) === 1);
    await open('/settings/organisations');
    const pasted = page.locator('#admin-paste');
    await page.evaluate(() => document.body.append(Object.assign(document.createElement('textarea'), { id: 'admin-paste' })));
    await pasted.focus();
    await page.keyboard.press('ControlOrMeta+v');
    step('and pasted elsewhere', /^[0-9a-f-]{8,}$/.test(await pasted.inputValue()), await pasted.inputValue());
});

await session('webhook subscriptions', async () => {
    const project = `Hooks${RUN}`;
    await call(page, 'POST', '/projects', { name: project, upload_id: null, setup_type: 'Bounding Box', classes: ['car'] });
    for (const name of ['one', 'two']) {
        await call(page, 'POST', '/webhooks', { project, name, url: `https://example.com/${name}`, events: ['*'], enabled: true });
    }
    await open(`/projects/${project}/settings`);
    const panel = page.locator('#webhooks-panel');
    // What the first change is answered with is read before the second one.
    let first;
    const listing = await hold(page, /\/webhooks\?/, { answer: (route) => route.fulfill({ json: first }), times: 1 });
    await panel.getByLabel('Enable one').evaluate((box) => box.click());
    await listing.asked;
    first = await call(page, 'GET', `/webhooks?project=${project}`);
    await panel.getByLabel('Enable two').evaluate((box) => box.click());
    await eventually(() => call(page, 'GET', `/webhooks?project=${project}`), (all) => all.every((hook) => !hook.enabled));
    await listing.release();
    step('a list that comes late does not take the place of a later one', !await panel.getByLabel('Enable one').isChecked()
        && !await panel.getByLabel('Enable two').isChecked());

    const name = panel.locator('input[name="name"]');
    await panel.getByLabel('Edit one').click();
    const saving = await hold(page, /\/webhooks\/\d+$/, { times: 1 });
    await panel.getByRole('button', { name: 'Save subscription' }).click();
    await saving.asked;
    await panel.getByLabel('Edit two').click();
    await saving.release();
    step('one that is saved leaves the form of another open', await name.isVisible() && await name.inputValue() === 'two');
    await panel.getByRole('button', { name: 'Cancel' }).click();

    await page.route(/\/webhooks\/events/, (route) => route.fulfill(FAILED));
    await open(`/projects/${project}/settings`);
    await page.unroute(/\/webhooks\/events/);
    await panel.getByRole('button', { name: 'Try again' }).click();
    step('subscriptions that could not be read come by trying again', await eventually(() => panel.locator('.vh-table tbody tr[data-id]').count(), (count) => count === 2) === 2);
    forgive('500');
});

await finish();
