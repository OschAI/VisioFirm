/**
 * The admin console's Incidents section, in a real browser: a browser error
 * filed from a page, the seeded server, job and agent incidents, filters and
 * search, the detail pane, Resolve, Ignore, Copy as GitHub issue, retention,
 * the support bundle, and the badge and Overview tile.
 *
 * Runs against tests/e2e/serve.py, which seeds the server, job and agent
 * incidents. pwuser is the install's first account, so its administrator.
 * Screenshots go to E2E_SHOTS (default: visiofirm-shots/incidents in the system's temporary folder).
 * A console error other than the one this session throws fails it.
 */
import { mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { chromium } from 'playwright';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const SHOTS = process.env.E2E_SHOTS ?? join(tmpdir(), 'visiofirm-shots', 'incidents');
mkdirSync(SHOTS, { recursive: true });
const THROWN = 'e2e drawing failed for ada@lab.example';

const consoleErrors = [];
const pageErrors = [];
const steps = [];

function step(name, ok, detail = '') {
    steps.push({ name, ok, detail });
    console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name.padEnd(62)} ${detail}`);
}

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 1200 }, acceptDownloads: true });
await context.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: BASE });
const page = await context.newPage();
page.on('console', (msg) => {
    // The session asks for a 404 and a 422 on purpose.
    if (msg.type() === 'error' && !msg.text().includes(THROWN.split(' for ')[0]) && !/status of 4(04|22)/.test(msg.text())) consoleErrors.push({ url: page.url(), text: msg.text() });
});
page.on('pageerror', (err) => {
    if (!err.message.includes(THROWN.split(' for ')[0])) pageErrors.push({ url: page.url(), text: err.message });
});

const api = (method, path, body) => page.evaluate(async ([method, path, body]) => {
    const res = await fetch(`/api/v1${path}`, {
        method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined,
    });
    return { status: res.status, headers: { requestId: res.headers.get('X-Request-ID') }, body: res.status === 204 ? null : await res.json() };
}, [method, path, body]);

const rows = () => page.locator('.inc-tbl tbody tr[data-id]');
const rowFor = (text) => page.locator('.inc-tbl tbody tr[data-id]', { hasText: text });

/** Open an incident from the list and wait for its detail. */
async function pick(text) {
    const row = rowFor(text);
    const id = await row.getAttribute('data-id');
    await row.locator('.inc-title').click();
    await page.locator(`.inc-detail .inc-ref[aria-label^="Copy incident id"]`, { hasText: `inc ${id.slice(0, 4)}` }).waitFor();
    return id;
}

async function section() {
    await page.goto(`${BASE}/admin/incidents`, { waitUntil: 'networkidle' });
    await page.locator('.inc-tbl').waitFor();
}

try {
    await page.goto(`${BASE}/auth/login`);
    await page.fill('input[name="identifier"]', 'pwuser');
    await page.fill('input[name="password"]', 'pw-secret');
    await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

    // ------------------------------------------------------- a browser error
    const filed = page.waitForResponse((res) => res.url().endsWith('/api/v1/client-errors'));
    await page.evaluate((message) => {
        window.setTimeout(() => { throw new TypeError(message); }, 0);
    }, THROWN);
    const report = await filed;
    const reportBody = await report.json();
    step('an uncaught error is reported from the page', report.status() === 202 && /^[0-9a-f]{12}$/.test(reportBody.incident), `incident ${reportBody.incident}`);

    // A refusal is not an incident, and every answer has a request id.
    const missing = await api('GET', '/projects/no-such-project');
    step('a 404 carries its request id, and no incident', missing.status === 404 && missing.body.request_id === missing.headers.requestId && !('incident' in missing.body), missing.body.request_id);

    // reportError() for the feedback UI, and incidentRef() of an ApiError.
    const reported = await page.evaluate(async () => {
        const { reportError, incidentRef, ApiError } = await import('/static/js/errorReporter.js');
        const id = await reportError(new RangeError('the e2e session asked for this'), { action: 'save annotations' });
        const ref = incidentRef(new ApiError('boom', 500, 'internal_error', 'req-0000abcd', 'abcdef123456', {}));
        const refused = await reportError(new ApiError('nope', 404, 'not_found', 'req-0000abce', null, {}));
        return { id, ref, refused };
    });
    step('reportError() files and resolves to the incident id', /^[0-9a-f]{12}$/.test(reported.id ?? ''), reported.id);
    step('incidentRef() gives the incident and request ids', reported.ref.incident === 'abcdef123456' && reported.ref.requestId === 'req-0000abcd');
    step('a refused request is not reported', reported.refused === null);

    // --------------------------------------------------------- the section
    await section();
    const badge = await page.locator('#incidents-badge').textContent();
    step('the nav badge counts the open incidents', Number(badge) >= 5, `badge ${badge}`);
    const kpis = await page.locator('.adm-kpi__label').allTextContents();
    step('six KPI tiles', ['Open', 'Events, 24 h', 'People affected', 'Browser errors', 'Failed jobs', 'Error rate'].every((k) => kpis.includes(k)), kpis.join(', '));
    const sources = await page.locator('.inc-tbl tbody .adm-pill').allTextContents();
    step('server, job, agent and browser incidents are listed', ['server', 'job', 'agent', 'browser'].every((s) => sources.includes(s)), sources.join(', '));

    const server = rowFor('OperationalError');
    step('the seeded save failure is grouped into one incident', (await server.count()) === 1 && (await server.locator('.inc-num').first().textContent()) === '3');
    await pick('OperationalError');
    const detail = await page.locator('.inc-detail').innerText();
    step('the detail shows the route, the traceback and the breadcrumbs',
        detail.includes('/api/v1/projects/{name}/images/{filename}/annotations') && detail.includes('Traceback')
        && (await page.locator('.inc-crumbs li').count()) === 4 && (await page.locator('.inc-crumbs .bad').count()) === 1);
    step('the latest event names the person, the project and the server',
        detail.includes('pwuser') && detail.includes('PlaywrightDemo') && /Python 3\.[\d.]+ · SQLite/.test(detail));
    await page.screenshot({ path: `${SHOTS}/admin-incidents.png`, fullPage: true });

    // The browser's incident: its own frames, redacted, and the person's breadcrumbs.
    await pick('TypeError');
    const browserDetail = await page.locator('.inc-detail').innerText();
    step('a browser incident is redacted', !browserDetail.includes('ada@lab.example') && browserDetail.includes('<email>'));
    step('it keeps the page load as a breadcrumb', (await page.locator('.inc-crumbs li').count()) >= 1);
    await page.screenshot({ path: `${SHOTS}/admin-incidents-browser.png`, fullPage: true });

    // The failed job's incident.
    await pick('MemoryError');
    step('a failed job names its kind and id', /job preannotate [0-9a-f]+/.test(await page.locator('.inc-detail').innerText()));
    step('VisioFirm\'s frames are brought forward', (await page.locator('.inc-tb .own').count()) >= 1);

    // ------------------------------------------------------------ filters
    const all = await rows().count();
    await page.getByRole('button', { name: /^Source: all/ }).click();
    await page.getByRole('menuitemradio', { name: 'job' }).click();
    await page.locator('.inc-tbl').waitFor();
    await page.waitForFunction(() => [...document.querySelectorAll('.inc-tbl tbody .adm-pill')].every((s) => s.textContent === 'job'));
    step('the source filter keeps that source', (await rows().count()) === 1, `${all} -> ${await rows().count()}`);
    await page.screenshot({ path: `${SHOTS}/admin-incidents-source-menu.png` });
    await page.getByRole('button', { name: /^Source: job/ }).click();
    await page.getByRole('menuitemradio', { name: 'all' }).click();
    await page.waitForFunction((n) => document.querySelectorAll('.inc-tbl tbody tr[data-id]').length === n, all);

    await page.fill('.inc-search', 'e2e-save-0001');
    await page.waitForFunction(() => document.querySelectorAll('.inc-tbl tbody tr[data-id]').length === 1);
    step('a request id finds its incident', (await rowFor('OperationalError').count()) === 1);
    await page.fill('.inc-search', '');
    await page.waitForFunction((n) => document.querySelectorAll('.inc-tbl tbody tr[data-id]').length === n, all);

    // ------------------------------------------------- Copy as GitHub issue
    await pick('OperationalError');
    await page.getByRole('button', { name: 'Copy as GitHub issue' }).click();
    await page.locator('.inc-detail .vf-flash-ok').waitFor();
    const issue = await page.evaluate(() => navigator.clipboard.readText());
    step('Copy as GitHub issue copies a redacted report', issue.includes('OperationalError') && !issue.includes('pwuser') && !issue.includes('/home/'),
        `${issue.length} characters`);

    // --------------------------------------------------- resolve and ignore
    const serverId = await rowFor('OperationalError').getAttribute('data-id');
    await page.locator('.inc-detail [data-action="resolved"]').click();
    await page.waitForFunction((id) => !document.querySelector(`.inc-tbl tr[data-id="${id}"]`), serverId);
    step('Resolve takes it off the open list', true);
    step('the badge follows', Number(await page.locator('#incidents-badge').textContent()) === Number(badge) - 1);
    await page.locator('.vb-segmented [data-status="resolved"]').click();
    await page.locator(`.inc-tbl tr[data-id="${serverId}"]`).waitFor();
    await pick('OperationalError');
    await page.locator('.inc-detail [data-action="open"]').click();
    await page.waitForFunction((id) => !document.querySelector(`.inc-tbl tr[data-id="${id}"]`), serverId);
    step('Reopen puts it back', (await api('GET', `/admin/incidents/${serverId}`)).body.status === 'open');

    await page.locator('.vb-segmented [data-status="open"]').click();
    await rowFor('TimeoutError').waitFor();
    const agentId = await pick('TimeoutError');
    await page.locator('.inc-detail [data-action="ignored"]').click();
    await page.waitForFunction((id) => !document.querySelector(`.inc-tbl tr[data-id="${id}"]`), agentId);
    const ignoredCount = await page.locator('.vb-segmented [data-status="ignored"] [data-count]').textContent();
    step('Ignore moves it to Ignored', ignoredCount === '1', `ignored ${ignoredCount}`);
    await api('PATCH', `/admin/incidents/${agentId}`, { status: 'open' });

    // ------------------------------------------------------------ retention
    await page.fill('input[name="retention_days"]', '60');
    await page.click('.inc-retention button[type="submit"]');
    await page.locator('.inc-foot', { hasText: 'Saved.' }).waitFor();
    step('retention is saved', (await api('GET', '/admin/incidents/settings')).body.retention_days === 60);
    await page.fill('input[name="retention_days"]', '0');
    await page.locator('input[name="retention_days"]').blur();
    step('a value out of range is brought back into it', (await page.inputValue('input[name="retention_days"]')) === '1');
    await page.locator('input[name="retention_days"]').press('ArrowUp');
    step('arrow keys step it', (await page.inputValue('input[name="retention_days"]')) === '2');
    await api('PUT', '/admin/incidents/settings', { retention_days: 90, max_events: 50 });

    // ------------------------------------------------------- support bundle
    const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('link', { name: 'Support bundle' }).click()]);
    step('the support bundle downloads', /^visiofirm-support-.*\.zip$/.test(download.suggestedFilename()), download.suggestedFilename());

    // ------------------------------------------------------------- overview
    await page.goto(`${BASE}/admin/overview`, { waitUntil: 'networkidle' });
    const tile = page.locator('.adm-kpi', { hasText: 'Open incidents' });
    await tile.waitFor();
    step('the Overview has an Open incidents tile', Number(await tile.locator('.adm-kpi__value').textContent()) >= 5);
    await page.screenshot({ path: `${SHOTS}/admin-overview.png` });

    // A narrow window stacks the list over the detail.
    await page.setViewportSize({ width: 900, height: 1100 });
    await section();
    await page.screenshot({ path: `${SHOTS}/admin-incidents-narrow.png`, fullPage: true });
    step('a narrow window stacks the detail under the list',
        (await page.locator('.inc-detail').boundingBox()).y > (await page.locator('.inc-list').boundingBox()).y + 50);
} catch (error) {
    step('session ran to the end', false, String(error).split('\n')[0]);
    await page.screenshot({ path: `${SHOTS}/failure.png`, fullPage: true }).catch(() => {});
} finally {
    await browser.close();
}

step('no unexpected console errors', consoleErrors.length === 0, JSON.stringify(consoleErrors).slice(0, 300));
step('no unexpected page errors', pageErrors.length === 0, JSON.stringify(pageErrors).slice(0, 300));
const failed = steps.filter((s) => !s.ok);
console.log(`\n${steps.length - failed.length}/${steps.length} passed`);
process.exit(failed.length ? 1 : 0);
