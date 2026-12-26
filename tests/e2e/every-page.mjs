/**
 * Every page but the editors (dashboard, new project, project settings,
 * Settings, the admin console, sign-in): no browser-native control or title=
 * tooltip left, a few of their components driven, and axe on each: no serious
 * or critical violation.
 */
import AxeBuilder from '@axe-core/playwright';
import { BASE, PROJECT, axe, browser, makeProject, note, page, run, shot, step, tipText } from './feedback-lib.mjs';
import { settled, visit } from './waits.mjs';

await run(async () => {
  await makeProject();

  /** No browser-native control or title= tooltip on screen, and axe is clean. */
  async function sweep(name, path, ready) {
    await visit(page, `${BASE}${path}`);
    if (ready) await page.locator(ready).first().waitFor();
    await settled(page);
    const native = await page.evaluate(() => [
      ...document.querySelectorAll('body [title], select:not(.vf-sel__native), input[type="number"], input[type="color"], input[type="date"]'),
    ].map((e) => e.outerHTML.slice(0, 100)));
    step(`${name}: only VisioFirm controls`, native.length === 0, native.join(' | '));
    await axe(name);
  }
  await sweep('dashboard', '/dashboard/', '.project-card');
  await page.locator(`.project-card[data-project="${PROJECT}"] .project-settings`).hover();
  await page.waitForFunction(() => document.getElementById('vf-tip')?.matches(':popover-open'));
  step('dashboard: the settings gear has a VisioFirm tooltip', (await tipText()) === 'Project settings');
  await shot('page-dashboard');
  await sweep('new project', '/projects/new', '#project-name');
  await sweep('project settings', `/projects/${PROJECT}/settings`, '#layout-classes tr');
  const width = page.locator('#layout-defaults input[aria-label="Line width"]');
  const before = Number(await width.inputValue());
  await width.focus();
  await page.keyboard.press('ArrowUp');
  step('project settings: line width is a stepper', Number(await width.inputValue()) === before + 0.5, `${before} -> ${await width.inputValue()}`);
  await page.click('#layout-classes tr[data-class="car"] button[aria-label="car colour"]');
  step('project settings: a class colour opens the swatch picker', await page.locator('.vf-colour-pop:popover-open').count() === 1);
  await shot('page-project-settings');
  await page.keyboard.press('Escape');
  await sweep('settings: account', '/settings/account', 'main form');
  await sweep('settings: preferences', '/settings/preferences', '[data-pref]');
  await sweep('settings: security', '/settings/security', '#tokens-list');
  await sweep('settings: assistant', '/settings/assistant', '#provider-form');
  await sweep('settings: organisations', '/settings/organisations', '.ws-card');
  for (const section of ['overview', 'usage', 'users', 'orgs', 'projects', 'access', 'agents', 'system', 'audit', 'incidents']) {
    await sweep(`admin: ${section}`, `/admin/${section}`, '.adm-head h1');
  }

  // An account action is a VisioFirm select, and asks in a VisioFirm dialog.
  await visit(page, `${BASE}/admin/users`);
  const actions = page.locator('.adm-table tr', { hasText: 'outsider' }).locator('.vf-sel__btn');
  await actions.focus();
  await page.keyboard.press('Enter');
  await page.getByRole('option', { name: 'Sign out everywhere' }).click();
  const ask = page.locator('dialog.vf-dialog[open]');
  await ask.waitFor();
  step('admin: an account action asks first', (await ask.innerText()).includes('Sign outsider out of every browser?'));
  await shot('page-admin-confirm');
  await page.keyboard.press('Escape');
  await ask.waitFor({ state: 'detached' });
  step('admin: Esc cancels, and the select is back to Actions…', (await actions.innerText()).startsWith('Actions'));

  // Incidents: the period is a date range with presets.
  await visit(page, `${BASE}/admin/incidents`);
  const period = page.getByRole('button', { name: /^Period:/ });
  step('incidents: the period reads Last 14 days', (await period.innerText()).includes('Last 14 days'));
  await period.click();
  await page.getByRole('button', { name: 'Last 7 days' }).click();
  await page.waitForFunction(() => document.querySelector('.adm-head .vf-sel__value')?.textContent === 'Last 7 days');
  step('incidents: a preset changes the period', true);
  await shot('page-admin-incidents');

  // The message after a redirect is a note in the tray, and leaves the address.
  await visit(page, `${BASE}/dashboard/?flash=success&message=${encodeURIComponent('Signed in from the sweep')}`);
  await note('Signed in from the sweep').waitFor();
  step('a redirect message is a tray note', !page.url().includes('flash='), page.url().replace(BASE, ''));

  // The sign-in page, signed out.
  const guestContext = await browser.newContext();
  const guest = await guestContext.newPage();
  await visit(guest, `${BASE}/auth/login?flash=error&message=${encodeURIComponent('Invalid username/email or password')}`);
  await guest.locator('.vf-tray .vf-note--error', { hasText: 'Invalid username' }).waitFor();
  const guestNative = await guest.locator('body [title], select:not(.vf-sel__native)').count();
  const guestAxe = (await new AxeBuilder({ page: guest }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze())
    .violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
  step('sign-in: a refused sign-in is an error note; axe clean', guestNative === 0 && guestAxe.length === 0,
       guestAxe.map((v) => v.id).join(', '));
  await guestContext.close();
});
