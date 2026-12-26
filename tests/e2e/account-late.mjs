/**
 * The account's pages and the assistant while their requests take their time,
 * or fail: pressed twice, a thing is made once; a list follows what was made;
 * an answer for a conversation left stays out of the next; what fails is said.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does. The assistant's
 * model is answered for here: assistant.mjs talks to a scripted one.
 */
import { BASE, RUN, call, finish, login, problems, session, step } from './keyboard-lib.mjs';
import { eventually, hold, settled, visit } from './waits.mjs';

const page = await login('pwuser');
const FAILED = { status: 500, contentType: 'application/json', body: '{"error":{"code":"internal_error","message":"Not now."}}' };
const forgive = (text) => problems.splice(0, problems.length, ...problems.filter((problem) => !problem.includes(text)));
const open = (path) => visit(page, `${BASE}${path}`);
const twice = (button) => button.evaluate((element) => { element.click(); element.click(); });
const said = (where) => eventually(() => page.locator(`${where} .vf-flash-error`).count());
/** Requests of one kind, counted as they are made. */
function count(method, pattern) {
    const made = [];
    page.on('request', (request) => { if (request.method() === method && pattern.test(request.url())) made.push(request); });
    return made;
}

await session('signing in, when it fails', async () => {
    const other = await login('pwuser');
    await page.route(/\/me\/passkeys$/, (route) => route.fulfill(FAILED));
    await open('/settings/security');
    step('passkeys that cannot be read are told of in their own card', await said('#passkeys-feedback') === 1);
    await page.unroute(/\/me\/passkeys$/);
    await page.route(/\/me\/sessions\/[^/]+$/, (route) => route.fulfill(FAILED));
    await page.locator('#sessions-list').getByRole('button', { name: 'Sign out' }).first().click();
    step('a browser that cannot be signed out is told of', await said('#sessions-feedback') === 1);
    await page.unroute(/\/me\/sessions\/[^/]+$/);
    await other.context().close();
    forgive('500');
});

await session('a token asked for twice', async () => {
    await open('/settings/security');
    const name = `nightly ${RUN}`;
    await page.fill('#token-form [name="name"]', name);
    await twice(page.locator('#token-form button[type="submit"]'));
    await page.locator('#token-created .vf-flash').waitFor();
    await eventually(() => page.locator('#tokens-list', { hasText: name }).count());
    await settled(page);
    step('one is made', (await call(page, 'GET', '/me/tokens')).filter((token) => token.name === name).length === 1);
});

await session('an organisation and its invitations', async () => {
    const { slug } = await call(page, 'POST', '/orgs', { name: `Late Invites ${RUN}` });
    await open('/settings/organisations');
    const card = page.locator(`#${slug}`);
    await card.locator('.ws-invite-link button[type="submit"]').click();
    await card.locator('.ws-link-field').waitFor();
    step('a link made is among the pending invitations', await eventually(() => card.locator('.ws-pending').count()) === 1);
    step('and stays in view', (await card.locator('.ws-link-field').inputValue()).startsWith('http'));
    await page.route(/\/logo$/, (route) => route.fulfill(FAILED));
    const png = { name: 'logo.png', mimeType: 'image/png', buffer: Buffer.from('iVBORw0KGgo=', 'base64') };
    const field = card.locator('input[type="file"]');
    await field.setInputFiles(png);
    await page.locator('.vf-note').first().waitFor();
    step('a logo that failed can be picked again', await field.evaluate((input) => input.files.length) === 0);
    await page.unroute(/\/logo$/);
    forgive('500');
});

await session('preferences that cannot be reset', async () => {
    await open('/settings/preferences');
    await page.route(/\/preferences$/, (route) => route.fulfill(FAILED));
    await page.click('#preferences-reset');
    step('it says so', await eventually(async () => /could not/i.test(await page.locator('#preferences-status').textContent())));
    await page.unroute(/\/preferences$/);
    forgive('500');
});

const talk = { id: 'late-1', title: '', project: null, status: 'waiting', running: false, prompt_tokens: 0, completion_tokens: 0 };
const provider = { id: 1, name: 'Late', model: 'late', source: 'user', base_url: 'http://127.0.0.1:1/v1', is_local: true, vision: true };
const json = (body) => (route) => route.fulfill({ json: body });

await session('the assistant, answered late', async () => {
    await page.route(/\/agent\/status$/, json({ agents_enabled: true, chat_available: true, providers: [provider] }));
    await page.route(/\/agent\/sessions$/, json(talk));
    await page.route(/\/agent\/sessions\/late-1$/, json(talk));
    await page.route(/\/agent\/sessions\/late-1\/messages/, (route) => (route.request().method() === 'POST' ? route.fulfill({ json: {} })
        : route.fulfill({ json: { session: talk, messages: [{ seq: 1, role: 'event', content: {
            type: 'approval_required', tool_call_id: 'c1', name: 'delete_images', arguments: {}, preview: 'Two images' } }] } })));
    const sent = count('POST', /late-1\/messages$/);
    await open('/dashboard');
    const input = page.locator('.vf-assistant-input');
    if (!await input.isVisible()) await page.click('.vf-assistant-launcher');
    await input.fill('delete two');
    await input.evaluate((field) => {
        const enter = () => field.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
        enter();
        field.value = 'delete two';
        enter();
    });
    await page.locator('.vf-approval').first().waitFor();
    step('sent twice at once, a message is sent once', sent.length === 1, String(sent.length));

    const decision = await hold(page, /late-1\/approvals$/, { answer: json({}) });
    await page.locator('.vf-approval').first().getByRole('button', { name: 'Reject' }).click();
    await decision.asked;
    await page.getByRole('button', { name: 'New conversation' }).click();
    await decision.release();
    step('an approval answered late leaves the next conversation alone', !/Working/.test(await page.locator('.vf-assistant-status').textContent())
        && await page.locator('.vf-assistant-actions .vf-btn--primary').isEnabled());

    await page.evaluate(() => localStorage.setItem('vf-assistant', JSON.stringify({ session: 'late-1', open: true })));
    await page.unroute(/\/agent\/sessions\/late-1$/);
    await page.route(/\/agent\/sessions\/late-1$/, (route) => route.fulfill(FAILED));
    await open('/dashboard');
    const again = page.locator('.vf-assistant-log').getByRole('button', { name: 'Try again' });
    step('a conversation that cannot be read is told of', await eventually(() => again.count()) === 1);
    await page.unroute(/\/agent\/sessions\/late-1$/);
    await page.route(/\/agent\/sessions\/late-1$/, json(talk));
    if (await again.count()) await again.click();
    step('and can be read again', await eventually(() => page.locator('.vf-approval').count()) === 1);
    forgive('500');
});

await session('a message while the last conversation is read', async () => {
    const next = { ...talk, id: 'late-2', status: 'running' };
    await page.route(/\/agent\/status$/, json({ agents_enabled: true, chat_available: true, providers: [provider] }));
    await page.route(/\/agent\/sessions\/late-1$/, json(talk));
    await page.route(/\/agent\/sessions\/late-1\/messages/, json({ session: talk, messages: [{ seq: 1, role: 'user', content: { text: 'Said yesterday' } }] }));
    await page.route(/\/agent\/sessions\/late-2\/messages/, (route) => (route.request().method() === 'POST' ? route.fulfill({ json: {} })
        : route.fulfill({ json: { session: { ...next, status: 'idle' }, messages: [{ seq: 1, role: 'user', content: { text: 'Said today' } }] } })));
    await page.evaluate(() => localStorage.setItem('vf-assistant', JSON.stringify({ session: 'late-1', open: true })));
    const reading = await hold(page, /\/agent\/sessions\/late-1\/messages/, { times: 1 });
    await page.goto(`${BASE}/dashboard`, { waitUntil: 'domcontentloaded' });
    await reading.asked;
    const making = await hold(page, /\/agent\/sessions$/, { answer: json(next) });
    await page.locator('.vf-assistant-input').fill('Said today');
    await page.locator('.vf-assistant-input').press('Enter');
    await making.asked;
    await reading.release();
    await making.release();
    const log = page.locator('.vf-assistant-log');
    step('the message and its answers are in view', await eventually(() => log.getByText('Said today').count()) === 1 && await log.getByText('Said yesterday').count() === 0);
    step('and that conversation is the one remembered', await page.evaluate(() => JSON.parse(localStorage.getItem('vf-assistant')).session) === 'late-2');
});

await session('the assistant\'s settings', async () => {
    await page.route(/\/agent\/mcp$/, (route) => (route.request().method() === 'PUT' ? route.fulfill(FAILED) : route.fulfill({ json: {
        enabled: false, installed: true, version: '1', source: 'visiofirm-mcp', local: true, can_install_server: false,
        can_configure_clients: true, server_url: BASE, clients: [], connected: [] } })));
    await open('/settings/assistant');
    await page.locator('#mcp-toggle:not([disabled])').evaluate((toggle) => toggle.click());
    await settled(page);
    step('a switch that failed says why, and stays off', await said('#mcp-feedback') === 1 && !await page.locator('#mcp-toggle').isChecked());
    await page.unroute(/\/agent\/mcp$/);
    await page.route(/\/agent\/mcp$/, json({ enabled: true, installed: true, version: '1', source: 'visiofirm-mcp', local: true,
        can_install_server: false, can_configure_clients: true, server_url: BASE, clients: [], connected: [] }));
    const made = count('POST', /\/agent\/mcp\/snippets$/);
    await page.route(/\/agent\/mcp\/snippets$/, json({ token: 'x', clients: [], install: 'uvx visiofirm-mcp' }));
    await open('/settings/assistant');
    await twice(page.getByRole('button', { name: 'Show configuration snippets' }));
    await page.locator('#mcp-body code', { hasText: 'uvx' }).waitFor();
    step('snippets asked for twice make one token', made.length === 1, String(made.length));
    forgive('500');
});

await finish();
