/**
 * The Webhooks panel in a real browser: project settings (create from the
 * keyboard, the secret shown once, send test to a local receiver, the delivery
 * log with status/latency/redeliver, a failed test, edit, disable, delete with
 * the W4 confirm dialog and Escape), and the admin console's organisation-wide
 * section. Signs are verified against the received body with HMAC-SHA256.
 *
 * Runs against tests/e2e/serve.py, whose /dev/webhook-sink records POSTs.
 * Screenshots go to VF_SHOTS, by default visiofirm-shots/webhooks in the
 * system's temporary folder.
 */
import { createHmac } from 'node:crypto';
import { mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import AxeBuilder from '@axe-core/playwright';
import { launch, settled, visit } from './waits.mjs';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const SHOTS = process.env.VF_SHOTS ?? join(tmpdir(), 'visiofirm-shots', 'webhooks');
mkdirSync(SHOTS, { recursive: true });
const PROJECT = 'PlaywrightDemo';
const SINK = `${BASE}/dev/webhook-sink`;

const problems = [];
let passed = 0;
let failed = 0;
const steps = [];

function step(name, ok, detail = '') {
    steps.push({ name, ok, detail });
    if (ok) passed++;
    else failed++;
    console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name.padEnd(64)} ${detail}`);
}

const browser = await launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 1100 }, acceptDownloads: true });
await context.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: BASE });
const page = await context.newPage();
page.on('console', (msg) => {
    if (msg.type() === 'error') problems.push(`console: ${msg.text()} @ ${page.url()}`);
});
page.on('pageerror', (err) => problems.push(`pageerror: ${err.message} @ ${page.url()}`));
page.on('response', (res) => {
    if (res.status() >= 400 && !res.url().includes('/webhooks')) {
        problems.push(`${res.status()} ${res.url().replace(BASE, '')}`);
    }
});

const api = (method, path, body) => page.evaluate(async ([method, path, body]) => {
    const res = await fetch(`/api/v1${path}`, {
        method,
        headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    const text = await res.text();
    let parsed = null;
    try { parsed = text ? JSON.parse(text) : null; } catch { parsed = text; }
    return { status: res.status, body: parsed };
}, [method, path, body]);

const sink = (action, status, reset = false) => fetch(
    action === 'config' ? `${SINK}/config` : `${SINK}/requests`,
    action === 'config'
        ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status, reset }) }
        : undefined,
).then((res) => res.json());

async function snap(name, selector) {
    await settled(page);
    if (selector) await page.locator(selector).screenshot({ path: `${SHOTS}/${name}.png` });
    else await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
}

async function axe(name, include) {
    await page.evaluate(() => Promise.all(document.getAnimations()
        .filter((a) => a.effect?.getComputedTiming().iterations !== Infinity)
        .map((a) => a.finished.catch(() => null))));
    const builder = new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).include(include);
    const { violations } = await builder.analyze();
    const bad = violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
    step(`axe: ${name}`, bad.length === 0,
        bad.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`).join(', '));
}

try {
    await page.goto(`${BASE}/auth/login`);
    await page.fill('input[name="identifier"]', 'pwuser');
    await page.fill('input[name="password"]', 'pw-secret');
    await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

    // Clean any subscriptions left from an earlier run on this server.
    const before = await api('GET', `/webhooks?project=${PROJECT}`);
    for (const hook of before.body ?? []) await api('DELETE', `/webhooks/${hook.id}`);
    await sink('config', 200, true);

    // ------------------------------------------------------- project settings
    await visit(page, `${BASE}/projects/${PROJECT}/settings#webhooks`);
    await page.locator('#webhooks-panel .vh-head').waitFor();
    step('project settings has a Webhooks panel', await page.locator('#webhooks-title').isVisible());
    step('the nav links to it', await page.locator('.vf-settings-nav a[href="#webhooks"]').count() === 1);
    step('empty state explains subscriptions', (await page.locator('#webhooks-panel .vh-empty').first().innerText()).includes('No webhook'));
    await axe('project settings webhooks (empty)', '#webhooks');
    await snap('01-project-webhooks-empty', '#webhooks');

    // Create from the keyboard: focus New subscription, Enter, fill, Space on a checkbox, Enter to save.
    const newButton = page.locator('#webhooks-panel [data-action="new-webhook"]');
    await newButton.focus();
    await page.keyboard.press('Enter');
    await page.locator('#webhooks-panel .vh-form').waitFor();
    step('keyboard opens the subscription form', await page.locator('#webhooks-panel .vh-form').isVisible());
    const form = page.locator('#webhooks-panel .vh-form');
    await page.keyboard.type('Review hook');
    await page.keyboard.press('Tab');
    await page.keyboard.type(`${SINK}`);
    const savedEvent = form.locator('input[name="events"][value="annotations.saved"]');
    await savedEvent.focus();
    await page.keyboard.press('Space');
    step('a checkbox toggles from the keyboard', await savedEvent.isChecked());
    await axe('webhook form', '#webhooks');
    await snap('02-webhook-form', '#webhooks');
    await form.locator('button[type="submit"]').focus();
    await page.keyboard.press('Enter');
    await page.locator('#webhooks-panel .vh-secret:not([hidden])').waitFor();
    const secretText = await page.locator('#webhooks-panel .vh-secret__value').innerText();
    step('creating shows the signing secret once', secretText.startsWith('whsec_') && secretText.length > 30, `${secretText.slice(0, 10)}…`);
    step('the form closes after saving', !(await form.isVisible()));
    await snap('03-webhook-secret', '#webhooks');

    const listed = (await api('GET', `/webhooks?project=${PROJECT}`)).body;
    step('the subscription is listed without its secret', listed.length === 1 && listed[0].name === 'Review hook' && listed[0].events.join() === 'annotations.saved' && !('secret' in listed[0]));
    const hookId = listed[0].id;
    step('the row is in the table', await page.locator(`#webhooks-panel .vh-table tbody tr[data-id="${hookId}"]`).count() === 1);

    // Copy the secret from the callout with the keyboard.
    await page.locator('#webhooks-panel [data-action="copy-secret"]').focus();
    await page.keyboard.press('Enter');
    await settled(page);
    step('the copy button copies the secret', (await page.evaluate(() => navigator.clipboard.readText())) === secretText);

    // Send test: signed delivery logged and received.
    await page.locator(`#webhooks-panel tr[data-id="${hookId}"] [data-action="test-webhook"]`).click();
    const logRow = page.locator('#webhooks-panel .vh-deliveries tbody tr[data-event="webhook.test"]').first();
    await logRow.locator('.vh-status--success').waitFor();
    const logText = await logRow.innerText();
    step('Send test succeeds and appears in the delivery log', logText.includes('success') && /200/.test(logText) && /\d+ ms/.test(logText), logText.replace(/\s+/g, ' '));
    const requests = (await sink('requests')).requests;
    const first = requests.at(-1);
    const expected = `sha256=${createHmac('sha256', secretText).update(first.body).digest('hex')}`;
    step('the payload is signed with HMAC-SHA256 over the raw body', first.headers['x-visiofirm-signature'] === expected);
    step('the delivery carries the event, id and timestamp headers', first.headers['x-visiofirm-event'] === 'webhook.test' && /^[0-9a-f]{32}$/.test(first.headers['x-visiofirm-delivery']) && /^\d+$/.test(first.headers['x-visiofirm-timestamp']));
    const payload = JSON.parse(first.body);
    step('the payload is JSON with the event, project and actor', payload.event === 'webhook.test' && payload.project === PROJECT && payload.data.message === 'Test delivery from VisioFirm');
    await axe('delivery log', '#webhooks');
    await snap('04-webhook-delivery-log', '#webhooks');

    // Redeliver: same payload, new delivery row.
    await logRow.locator('[data-action="redeliver"]').click();
    await page.waitForFunction(() => document.querySelectorAll('#webhooks-panel .vh-deliveries tbody tr').length >= 2
        && [...document.querySelectorAll('#webhooks-panel .vh-deliveries tbody tr .vh-status')].every((el) => el.textContent !== 'pending'));
    const afterRedeliver = (await sink('requests')).requests;
    step('Redeliver posts again and adds a delivery row', afterRedeliver.length >= 2 && afterRedeliver.at(-1).body === first.body
        && await page.locator('#webhooks-panel .vh-deliveries tbody tr').count() >= 2);

    // A failed test: the sink answers 500; the log records the response.
    await sink('config', 500, false);
    await page.locator(`#webhooks-panel tr[data-id="${hookId}"] [data-action="test-webhook"]`).click();
    const failedRow = page.locator('#webhooks-panel .vh-deliveries tbody tr', { has: page.locator('.vh-status--failed') }).first();
    await failedRow.waitFor();
    const failedText = await failedRow.innerText();
    step('a 500 response is logged as a failed delivery with its status', failedText.includes('failed') && failedText.includes('500'));
    await snap('05-webhook-failed-test', '#webhooks');
    await sink('config', 200, false);

    // Edit the name and add an event; then disable and re-enable with the switch.
    await page.locator(`#webhooks-panel tr[data-id="${hookId}"] [data-action="edit-webhook"]`).click();
    await form.waitFor();
    step('edit fills the form', (await form.locator('input[name="name"]').inputValue()) === 'Review hook'
        && (await form.locator('input[name="url"]').inputValue()) === SINK
        && await savedEvent.isChecked());
    await form.locator('input[name="name"]').fill('Review hook renamed');
    await form.locator('input[name="events"][value="comment.created"]').check();
    await form.locator('button[type="submit"]').click();
    await page.locator(`#webhooks-panel tr[data-id="${hookId}"]`, { hasText: 'Review hook renamed' }).waitFor();
    const edited = (await api('GET', `/webhooks/${hookId}`)).body;
    step('editing saves the name and events', edited.name === 'Review hook renamed' && edited.events.includes('annotations.saved') && edited.events.includes('comment.created'));

    const toggle = page.locator(`#webhooks-panel tr[data-id="${hookId}"] .vf-switch input`);
    await toggle.click();
    await page.waitForFunction((id) => fetch(`/api/v1/webhooks/${id}`).then((r) => r.json()).then((h) => h.enabled === false), hookId);
    step('the switch disables the subscription', (await api('GET', `/webhooks/${hookId}`)).body.enabled === false);
    await toggle.click();
    await page.waitForFunction((id) => fetch(`/api/v1/webhooks/${id}`).then((r) => r.json()).then((h) => h.enabled === true), hookId);
    step('and enables it again', (await api('GET', `/webhooks/${hookId}`)).body.enabled === true);
    await snap('06-webhook-list-edited', '#webhooks');

    // Delete: Escape cancels, Enter on the confirm deletes.
    const del = page.locator(`#webhooks-panel tr[data-id="${hookId}"] [data-action="delete-webhook"]`);
    await del.click();
    await page.locator('dialog.vf-dialog[open]').waitFor();
    step('delete asks with the W4 confirm dialog', (await page.locator('dialog.vf-dialog[open]').innerText()).includes('Review hook renamed'));
    await page.keyboard.press('Escape');
    await settled(page);
    step('Escape keeps the subscription', (await api('GET', '/webhooks', undefined)).body.some((h) => h.id === hookId));
    await del.click();
    await page.locator('dialog.vf-dialog[open] button[type="submit"]').click();
    await page.locator('#webhooks-panel .vh-empty', { hasText: 'No webhook subscriptions' }).waitFor();
    step('confirming deletes the subscription', !(await api('GET', '/webhooks', undefined)).body.some((h) => h.id === hookId));
    step('the delivery log empties with it', await page.locator('#webhooks-panel .vh-log').innerText().then((t) => t.includes('Choose a subscription')));

    // ---------------------------------------------------------- admin console
    const adminOrgs = (await api('GET', '/admin/orgs')).body;
    const orgSlug = adminOrgs[0].slug;
    const adminHook = await api('POST', '/webhooks', { url: SINK, events: ['image.assigned'], name: 'Org hook', org: orgSlug });
    step('an organisation-scoped subscription can be created', adminHook.status === 201 && adminHook.body.scope === 'org');
    const ofProject = (await api('GET', `/projects/${PROJECT}/settings`)).body.org;
    const heard = await api('POST', '/webhooks', { url: SINK, events: ['image.assigned'], name: 'Hears all', org: ofProject });
    await visit(page, `${BASE}/projects/${PROJECT}/settings`);
    const theirs = page.locator('#webhooks-panel tr', { hasText: 'Hears all' });
    await theirs.waitFor();
    step('a project names the subscriptions of its organisation, to look at', await theirs.locator('button').count() === 0
        && await theirs.locator('input').isDisabled() && /whole workspace/.test(await theirs.innerText()), await theirs.innerText());
    await axe('project webhooks', '#webhooks-panel');
    await api('DELETE', `/webhooks/${heard.body.id}`);
    await visit(page, `${BASE}/admin/webhooks`);
    await page.locator('#admin-main .vh-head').waitFor();
    await settled(page);
    const orgSelect = page.locator('#admin-main select.vf-select');
    if ((await orgSelect.inputValue()) !== orgSlug) {
        await orgSelect.selectOption(orgSlug);
        await settled(page);
    }
    await page.locator('#admin-main .vh-table tbody tr', { hasText: SINK }).first().waitFor();
    step('the admin console lists org-wide subscriptions', (await page.locator('#admin-main .vh-table tbody tr').count()) >= 1);
    await axe('admin webhooks', '#admin-main');
    await page.locator('#admin-main .vh-table tbody tr', { hasText: SINK }).first().locator('[data-action="test-webhook"]').click();
    await page.locator('#admin-main .vh-deliveries tbody tr .vh-status--success').first().waitFor();
    step('the admin panel sends a test and shows the delivery log', await page.locator('#admin-main .vh-deliveries tbody tr').count() >= 1);
    await snap('07-admin-webhooks');
    await api('DELETE', `/webhooks/${adminHook.body.id}`);

    // Narrow window keeps the panel usable.
    await page.setViewportSize({ width: 900, height: 1000 });
    await visit(page, `${BASE}/projects/${PROJECT}/settings#webhooks`);
    await page.locator('#webhooks-panel .vh-head').waitFor();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    step('a 900px window has no horizontal scroll', overflow <= 1, `overflow ${overflow}px`);

    step('no console or page errors', problems.length === 0, problems.join(' | '));
} finally {
    await browser.close();
}

console.log(`\n${passed} passed, ${failed} failed`);
if (failed || problems.length) {
    console.error(problems.join('\n'));
    process.exit(1);
}
