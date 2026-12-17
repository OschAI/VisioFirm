/**
 * Settings > Security in a real browser, as "secuser" so the other sessions
 * keep their sign-in: access tokens, passkeys through Chrome's virtual
 * authenticator (a real WebAuthn ceremony, no mocks), two-step sign-in with
 * codes computed like an authenticator app, recovery codes, sessions and the
 * password change. A single console error fails the session.
 */
import { createHmac } from 'node:crypto';
import { chromium } from 'playwright';

// WebAuthn refuses IP addresses as the site identity: passkeys need a name.
const BASE = (process.env.VF_BASE ?? 'http://127.0.0.1:8940').replace('127.0.0.1', 'localhost');
const USER = 'secuser';
let password = 'pw-secret';

const consoleErrors = [];
const steps = [];

function step(name, ok, detail = '') {
  steps.push({ name, ok, detail });
  console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name.padEnd(56)} ${detail}`);
}

/** The code an authenticator app shows for this base32 secret (RFC 6238, SHA-1, 6 digits, 30 s). */
function totp(secret, offset = 0) {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  let bits = '';
  for (const char of secret.replace(/=+$/, '')) bits += alphabet.indexOf(char).toString(2).padStart(5, '0');
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000) + offset));
  const mac = createHmac('sha1', key).update(counter).digest();
  const at = mac[mac.length - 1] & 0xf;
  return String((mac.readUInt32BE(at) & 0x7fffffff) % 1_000_000).padStart(6, '0');
}

const browser = await chromium.launch();

async function newPage() {
  const context = await browser.newContext({ viewport: { width: 1300, height: 950 } });
  const page = await context.newPage();
  page.on('console', (msg) => {
    // Refusals the session provokes on purpose (a wrong code, a revoked session) log a 400/401.
    if (msg.type() === 'error' && !/status of 40[01]/.test(msg.text())) consoleErrors.push({ url: page.url(), text: msg.text() });
  });
  page.on('pageerror', (err) => consoleErrors.push({ url: page.url(), text: err.message }));
  page.on('response', (res) => {
    if (res.status() >= 500) consoleErrors.push({ url: res.url(), text: `HTTP ${res.status()}` });
  });
  // The page asks with VisioFirm's dialogs; a browser dialog is a regression.
  page.on('dialog', (dialog) => {
    consoleErrors.push({ url: page.url(), text: `native ${dialog.type()}: ${dialog.message()}` });
    void dialog.dismiss();
  });
  return page;
}

/** Answer VisioFirm's open confirm dialog with its main button. */
async function confirmDialog(page) {
  const dialog = page.locator('dialog.vf-dialog[open]');
  await dialog.locator('button[type="submit"]').click();
  await dialog.waitFor({ state: 'detached' });
}

async function signIn(page, code) {
  await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
  await page.fill('input[name="identifier"]', USER);
  await page.fill('input[name="password"]', password);
  await page.click('button[type="submit"]');
  if (code) {
    await page.waitForURL(/auth\/2fa/);
    await page.fill('input[name="code"]', code());
    await page.click('button[type="submit"]');
  }
  await page.waitForURL(/dashboard/);
}

async function openSecurity(page) {
  await page.goto(`${BASE}/settings/security`, { waitUntil: 'networkidle' });
  await page.locator('#sessions-list .vf-row').first().waitFor();
}

try {
  // ------------------------------------------------------------------ sign in
  const page = await newPage();
  await signIn(page);
  await page.click('.menu-icon');
  await page.click('a.security-settings');
  await page.waitForURL(/settings\/security/);
  await page.locator('#sessions-list .vf-row').first().waitFor();
  step('security page opens from the sidebar', await page.locator('h1', { hasText: 'Security' }).count() === 1);
  step('this browser is listed as signed in',
       (await page.locator('#sessions-list').innerText()).includes('this browser'));

  // ------------------------------------------------------------------- tokens
  // Two projects of its own: the token below may reach only the first.
  for (const name of ['KeyOpen', 'KeyHidden']) {
    const made = await page.evaluate(async (body) => (await fetch('/api/v1/projects', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    })).status, { name, setup_type: 'Bounding Box', classes: ['thing'] });
    if (made !== 201) throw new Error(`could not create ${name}: ${made}`);
  }
  await page.fill('#token-form input[name="name"]', 'e2e read-only');
  await page.selectOption('#token-form select[name="access"]', 'read');
  await page.selectOption('#token-form select[name="scope"]', 'some');
  await page.locator('#token-projects .vf-chipsel input').fill('KeyO');
  await page.getByRole('option', { name: 'KeyOpen' }).click();
  await page.keyboard.press('Escape');
  step('the project picker is a filterable list of chips',
       (await page.locator('#token-projects .vf-chipsel__chip').innerText()).startsWith('KeyOpen'));
  await page.click('#token-form button[type="submit"]');
  const created = page.locator('#token-created input');
  await created.waitFor();
  const token = await created.inputValue();
  step('creates a narrowed token, shown once', token.startsWith('vfp_'));
  const bearer = { Authorization: `Bearer ${token}` };
  const reads = await fetch(`${BASE}/api/v1/projects/KeyOpen/images`, { headers: bearer });
  const hidden = await fetch(`${BASE}/api/v1/projects/KeyHidden/images`, { headers: bearer });
  const writes = await fetch(`${BASE}/api/v1/projects/KeyOpen/classes`, {
    method: 'POST', headers: { ...bearer, 'Content-Type': 'application/json' }, body: JSON.stringify({ classes: ['nope'] }),
  });
  const mints = await fetch(`${BASE}/api/v1/me/tokens`, {
    method: 'POST', headers: { ...bearer, 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'more' }),
  });
  step('it reads its one project and nothing else',
       reads.status === 200 && [403, 404].includes(hidden.status), `${reads.status}/${hidden.status}`);
  step('it cannot write or mint tokens', writes.status === 403 && mints.status === 401, `${writes.status}/${mints.status}`);
  const row = page.locator('#tokens-list .vf-row', { hasText: 'e2e read-only' });
  step('listed with its access and project', /read only/.test(await row.innerText()) && /KeyOpen/.test(await row.innerText()));
  await row.locator('button', { hasText: 'Revoke' }).click();
  await confirmDialog(page);
  await row.waitFor({ state: 'detached' });
  const revoked = await fetch(`${BASE}/api/v1/me`, { headers: bearer });
  step('revoking it locks it out', revoked.status === 401);

  // ------------------------------------------------------------------ API key
  await page.click('#api-key-rotate');
  await confirmDialog(page);
  const key = await page.locator('#api-key-feedback input').inputValue();
  const keyWorks = await fetch(`${BASE}/api/v1/me`, { headers: { Authorization: `Bearer ${key}` } });
  step('a new API key is shown once and works', key.length > 20 && keyWorks.status === 200);

  // ----------------------------------------------------------------- passkeys
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('WebAuthn.enable');
  const { authenticatorId } = await cdp.send('WebAuthn.addVirtualAuthenticator', {
    options: { protocol: 'ctap2', transport: 'internal', hasResidentKey: true, hasUserVerification: true,
               isUserVerified: true, automaticPresenceSimulation: true },
  });
  await page.fill('#passkey-form input[name="name"]', 'Virtual key');
  await page.click('#passkey-form button[type="submit"]');
  await page.locator('#passkeys-list .vf-row', { hasText: 'Virtual key' }).waitFor();
  step('adds a passkey (real WebAuthn ceremony)', true);
  const { credentials } = await cdp.send('WebAuthn.getCredentials', { authenticatorId });
  step('the authenticator holds one discoverable credential', credentials.length === 1 && credentials[0].isResidentCredential);

  // Passwordless sign-in in a fresh browser holding the same credential.
  const other = await newPage();
  const otherCdp = await other.context().newCDPSession(other);
  await otherCdp.send('WebAuthn.enable');
  const second = await otherCdp.send('WebAuthn.addVirtualAuthenticator', {
    options: { protocol: 'ctap2', transport: 'internal', hasResidentKey: true, hasUserVerification: true,
               isUserVerified: true, automaticPresenceSimulation: true },
  });
  await otherCdp.send('WebAuthn.addCredential', { authenticatorId: second.authenticatorId, credential: credentials[0] });
  await other.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
  await other.click('#passkey-sign-in');
  await other.waitForURL(/dashboard/);
  step('signs in with the passkey alone, no password', true);
  await openSecurity(other);
  step('that session is recorded as a passkey sign-in',
       (await other.locator('#sessions-list .vf-row', { hasText: 'this browser' }).innerText()).includes('passkey'));
  await other.context().close();

  await page.reload({ waitUntil: 'networkidle' });
  const used = page.locator('#passkeys-list .vf-row', { hasText: 'Virtual key' });
  step('the passkey shows when it was last used', /last used/.test(await used.innerText()));
  await used.locator('button', { hasText: 'Rename' }).click();
  await page.locator('dialog.vf-dialog[open] input').fill('Desk key');
  await confirmDialog(page);
  const renamed = page.locator('#passkeys-list .vf-row', { hasText: 'Desk key' });
  await renamed.waitFor();
  step('renames the passkey', true);
  await renamed.locator('button', { hasText: 'Remove' }).click();
  await confirmDialog(page);
  await renamed.waitFor({ state: 'detached' });
  step('removes the passkey', (await page.locator('#passkeys-list').innerText()).includes('No passkey'));

  // --------------------------------------------------------- two-step sign-in
  await page.locator('#twofactor button', { hasText: 'Set up' }).click();
  const secret = await page.locator('[data-testid="totp-secret"]').innerText();
  step('shows a QR code and the key to type', await page.locator('#twofactor svg').count() === 1 && secret.length >= 16);
  await page.fill('#twofactor input[name="code"]', '000000');
  await page.click('#twofactor button[type="submit"]');
  await page.locator('#twofactor-feedback .vf-flash-error').waitFor();
  step('refuses a wrong code', true);
  await page.fill('#twofactor input[name="code"]', totp(secret));
  await page.click('#twofactor button[type="submit"]');
  const codes = page.locator('[data-testid="recovery-codes"] span');
  await codes.first().waitFor();
  const recovery = await codes.allInnerTexts();
  step('turns on and shows 10 recovery codes once', recovery.length === 10 && (await page.locator('#twofactor').innerText()).includes('On'));

  const twoStep = await newPage();
  // The code just used to turn it on cannot be replayed: wait for the next one.
  await signIn(twoStep, () => totp(secret, 1));
  step('sign-in asks for the app code, then lets you in', true);
  await twoStep.context().close();
  const viaRecovery = await newPage();
  await signIn(viaRecovery, () => recovery[0]);
  step('a recovery code also signs you in', true);
  await viaRecovery.context().close();
  const reused = await newPage();
  await reused.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
  await reused.fill('input[name="identifier"]', USER);
  await reused.fill('input[name="password"]', password);
  await reused.click('button[type="submit"]');
  await reused.waitForURL(/auth\/2fa/);
  await reused.fill('input[name="code"]', recovery[0]);
  await reused.click('button[type="submit"]');
  await reused.waitForLoadState('networkidle');
  step('the same recovery code does not work twice', /auth\/2fa/.test(reused.url()));
  await reused.context().close();

  await openSecurity(page);
  step('the codes left are counted', (await page.locator('#twofactor').innerText()).includes('9 recovery codes left'));
  await page.locator('#twofactor button', { hasText: 'Turn off' }).click();
  const prompt = await page.locator('#password-dialog').boundingBox();
  const viewport = page.viewportSize();
  step('the password prompt opens centred',
       !!prompt && !!viewport && Math.abs(prompt.x + prompt.width / 2 - viewport.width / 2) < 2);
  await page.fill('#password-dialog input[name="password"]', password);
  await page.click('#password-dialog button[value="ok"]');
  await page.locator('#twofactor button', { hasText: 'Set up' }).waitFor();
  step('turning it off asks for the password', true);

  // ----------------------------------------------------------------- sessions
  const elsewhere = await newPage();
  await signIn(elsewhere);
  await page.reload({ waitUntil: 'networkidle' });
  const before = await page.locator('#sessions-list .vf-row').count();
  await page.click('#sign-out-others');
  await page.locator('#sessions-feedback .vf-flash-ok').waitFor();
  const after = await page.locator('#sessions-list .vf-row').count();
  step('signs out everywhere else', before > 1 && after === 1, `${before} -> ${after}`);
  await elsewhere.goto(`${BASE}/dashboard/`, { waitUntil: 'networkidle' });
  step('the other browser is sent back to sign in', /auth\/login/.test(elsewhere.url()));
  await elsewhere.context().close();

  // ----------------------------------------------------------------- password
  await page.fill('#password-form input[name="current"]', password);
  await page.fill('#password-form input[name="next"]', 'a-new-pass-123');
  await page.fill('#password-form input[name="again"]', 'a-new-pass-123');
  await page.click('#password-form button[type="submit"]');
  await page.locator('#password-feedback .vf-flash-ok').waitFor();
  password = 'a-new-pass-123';
  await page.goto(`${BASE}/dashboard/`, { waitUntil: 'networkidle' });
  step('changing the password keeps this browser signed in', /dashboard/.test(page.url()));
  const fresh = await newPage();
  await signIn(fresh);
  step('the new password signs in', true);
  await fresh.context().close();
} catch (error) {
  step('session completed without throwing', false, error.message);
}

// ----------------------------------------------------------------- report
step('no console errors', consoleErrors.length === 0, consoleErrors.map((e) => `${e.url}: ${e.text}`).join(' | '));
await browser.close();
const failed = steps.filter((s) => !s.ok);
console.log(`\n${steps.length - failed.length}/${steps.length} passed`);
process.exit(failed.length ? 1 : 0);
