/**
 * The side menu, Settings, display preferences on the canvas, and a project's
 * settings page with its Danger zone, in a real browser.
 *
 * Runs against tests/e2e/serve.py and makes its own projects, so it can share
 * a server with the other sessions. A single console error fails the session.
 */
import { chromium } from 'playwright';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const PROJECT = 'SettingsDemo';
const DOOMED = 'DangerDemo';

const consoleErrors = [];
const pageErrors = [];
const steps = [];

function step(name, ok, detail = '') {
  steps.push({ name, ok, detail });
  console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name.padEnd(58)} ${detail}`);
}

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });

function watch(page) {
  // The archived and deleted checks expect a 409 and a 404.
  page.on('console', (msg) => {
    if (msg.type() === 'error' && !/status of 40[49]/.test(msg.text())) consoleErrors.push({ url: page.url(), text: msg.text() });
  });
  page.on('pageerror', (err) => pageErrors.push({ url: page.url(), text: err.message }));
  page.on('response', (res) => {
    if (res.status() >= 500) consoleErrors.push({ url: res.url(), text: `HTTP ${res.status()}` });
  });
  // The pages ask with VisioFirm's dialogs; a browser dialog is a regression.
  page.on('dialog', (dialog) => {
    pageErrors.push({ url: page.url(), text: `native ${dialog.type()}: ${dialog.message()}` });
    void dialog.dismiss();
  });
  return page;
}

const page = watch(await context.newPage());

/** A JSON call to the API with the page's session. */
const api = (method, path, body) => page.evaluate(async ([method, path, body]) => {
  const res = await fetch(`/api/v1${path}`, {
    method, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined,
  });
  return { status: res.status, body: res.status === 204 ? null : await res.json() };
}, [method, path, body]);

/** The canvas pixel over an image pixel, with the image fitted to the view as it opens. */
const pixelAt = (target, x, y) => target.evaluate(([x, y]) => {
  const canvas = document.getElementById('labeling-canvas');
  const zoom = Math.min(canvas.clientWidth / 640, canvas.clientHeight / 480) * 0.9;
  const left = (canvas.clientWidth - 640 * zoom) / 2;
  const top = (canvas.clientHeight - 480 * zoom) / 2;
  const ratio = window.devicePixelRatio || 1;
  return [...canvas.getContext('2d').getImageData(Math.round((left + x * zoom) * ratio), Math.round((top + y * zoom) * ratio), 1, 1).data];
}, [x, y]);

/** Confirm a Danger zone action from its dialog, typing the name when asked. */
async function danger(action, typed) {
  await page.locator(`.vf-danger [data-action="${action}"]`).click();
  await page.locator('#danger-dialog[open]').waitFor();
  if (typed !== undefined) await page.fill('input[name="confirm_name"]', typed);
  await Promise.all([page.waitForNavigation(), page.click('#danger-confirm')]);
  await page.waitForLoadState('networkidle');
}

try {
  // ------------------------------------------------------------------ sign in
  await page.goto(`${BASE}/auth/login`, { waitUntil: 'networkidle' });
  await page.fill('input[name="identifier"]', 'pwuser');
  await page.fill('input[name="password"]', 'pw-secret');
  await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

  // A project of its own: one image with one box on it.
  await api('POST', '/projects', { name: PROJECT, setup_type: 'Bounding Box', classes: ['car', 'van'] });
  await page.evaluate(async (name) => {
    const image = await (await fetch('/projects/PlaywrightDemo/images/shot0.png')).blob();
    const form = new FormData();
    form.append('files', image, 'pic.png');
    await fetch(`/api/v1/projects/${name}/images`, { method: 'POST', body: form });
  }, PROJECT);
  await api('PUT', `/projects/${PROJECT}/images/pic.png/annotations`,
            { annotations: [{ label: 'car', bbox: [120, 100, 200, 200] }] });

  // --------------------------------------------------------------- side menu
  await page.goto(`${BASE}/dashboard/`, { waitUntil: 'networkidle' });
  await page.click('.menu-icon');
  const menu = page.locator('.sidebar.open');
  await menu.waitFor();
  step('the menu shows who is signed in',
       (await menu.locator('.sidebar-who').innerText()).includes('pwuser@test.local'));
  step('it lists recent projects', await menu.locator(`a[href="/annotation/${PROJECT}"]`).count() === 1);
  const links = await menu.locator('a').evaluateAll((as) => as.map((a) => a.getAttribute('href')));
  const wanted = ['/dashboard/', '/settings/preferences', '/settings/account', '/settings/security',
                  '/settings/assistant', '/admin', '/settings/organisations', '/api/v1/docs', '/auth/logout'];
  step('it links Settings, Account, Docs and the rest', wanted.every((href) => links.includes(href)),
       wanted.filter((href) => !links.includes(href)).join(' '));
  await page.keyboard.press('Escape');
  step('Escape closes it', await page.locator('.sidebar.open').count() === 0);

  // ----------------------------------------------------------------- settings
  await page.goto(`${BASE}/settings`, { waitUntil: 'networkidle' });
  step('/settings opens the display settings', page.url().endsWith('/settings/preferences'), page.url());
  const navLinks = await page.locator('.vf-settings-nav a').evaluateAll((as) => as.map((a) => a.getAttribute('href')));
  // The admin console has its own layout; the settings nav only links to it.
  step('an administrator gets a link to the admin console', navLinks.includes('/admin'));
  const sections = navLinks.filter((href) => href.startsWith('/settings/'));
  for (const href of sections) {
    await page.goto(`${BASE}${href}`, { waitUntil: 'networkidle' });
    const active = (await page.locator('.vf-settings-nav a.is-active').innerText()).trim();
    const title = (await page.locator('.vf-settings h1').innerText()).trim();
    step(`${href} renders in the settings layout`, title.length > 0 && active.length > 0, `${active} / ${title}`);
  }
  step('every section is there', sections.length === 6, sections.join(' '));

  // --------------------------------------------- a preference, live on canvas
  const editor = page;
  await editor.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
  await editor.click('#viewport-btn-grid');
  await editor.waitForTimeout(1200);
  const before = await pixelAt(editor, 200, 200);

  const settings = watch(await context.newPage());
  await settings.goto(`${BASE}/settings/preferences`, { waitUntil: 'networkidle' });
  await settings.locator('input[data-pref="annotation_opacity"]').fill('0.1');
  await settings.locator('#preferences-status', { hasText: 'Saved' }).waitFor();
  await editor.waitForTimeout(500);
  const after = await pixelAt(editor, 200, 200);
  step('a change in Settings redraws an open editor, no reload',
       before.join() !== after.join(), `${before} -> ${after}`);
  const saved = await api('GET', '/me/preferences');
  step('and is saved on the server', saved.body.annotation_opacity === 0.1);

  await editor.click('#display-toggle');
  await editor.locator('#display-panel input[data-pref="show_labels"]').evaluate((input) => input.click());
  await editor.locator('.vf-display-panel__status', { hasText: 'Saved' }).waitFor();
  step('the editor Display menu saves too', (await api('GET', '/me/preferences')).body.show_labels === true);
  await settings.reload({ waitUntil: 'networkidle' });
  step('the settings page shows it', await settings.locator('input[data-pref="show_labels"]').isChecked());
  await settings.click('#preferences-reset');
  await settings.locator('#preferences-status', { hasText: 'Defaults restored' }).waitFor();
  step('Reset to defaults', (await api('GET', '/me/preferences')).body.annotation_opacity === 1);
  await settings.close();
  step('the editor links to its project settings',
       await editor.locator(`a[href="/projects/${PROJECT}/settings"]`).count() >= 1);

  // ------------------------------------------- project settings from the grid
  await page.goto(`${BASE}/dashboard/`, { waitUntil: 'networkidle' });
  await Promise.all([page.waitForURL(/\/settings$/),
                     page.click(`.project-card[data-project="${PROJECT}"] .project-settings`)]);
  step('the gear on a card opens the project settings', await page.locator('h1', { hasText: 'Project settings' }).count() === 1);

  await page.fill('#general-form input[name="name"]', 'Settings demo');
  await page.fill('#general-form textarea[name="labeling_guide"]', 'car: four wheels');
  await page.click('#general-form button[type="submit"]');
  await page.locator('#general-feedback', { hasText: 'Saved' }).waitFor();
  let current = (await api('GET', `/projects/${PROJECT}/settings`)).body;
  step('General: name and guide saved', current.name === 'Settings demo' && current.labeling_guide === 'car: four wheels');

  await page.fill('#class-add input', 'bus, tram');
  await page.click('#class-add button');
  await page.locator('#class-list li[data-class="tram"]').waitFor();
  await page.locator('#class-list li[data-class="tram"] input').fill('lorry');
  await page.locator('#class-list li[data-class="tram"] input').press('Enter');
  await page.locator('#class-list li[data-class="lorry"]').waitFor();
  await page.click('#class-list li[data-class="lorry"] button[aria-label="Move lorry up"]');
  await page.locator('#class-list li[data-class="lorry"] .vf-class-list__index', { hasText: '3' }).waitFor();
  await page.click('#class-list li[data-class="bus"] button[aria-label="Delete bus"]');
  await page.locator('dialog.vf-dialog[open] button[type="submit"]').click();
  await page.locator('#class-list li[data-class="bus"]').waitFor({ state: 'detached' });
  current = (await api('GET', `/projects/${PROJECT}/settings`)).body;
  step('Classes: add, rename, reorder, delete', current.classes.join() === 'car,van,lorry', current.classes.join());

  // The builder saves the whole schema, so it must know what the Classes card changed, and the
  // card's changes must leave the builder's own unsaved edits alone.
  const builderHas = (name) => page.waitForFunction((name) => ['task-list', 'fields-outline']
    .every((id) => document.getElementById(id).textContent.includes(name)), name, { timeout: 8000 })
    .then(() => true, () => false);
  await page.click('#field-add');
  const fieldDialog = page.locator('.vf-sdialog[open]');
  await fieldDialog.locator('input[aria-label="Field key"]').fill('weather');
  await fieldDialog.locator('button[type="submit"]').click();
  await page.locator('#schema-status', { hasText: 'unsaved' }).waitFor();
  await page.fill('#class-add input', 'moped');
  await page.click('#class-add button');
  await page.locator('#class-list li[data-class="moped"]').waitFor();
  await builderHas('moped');
  await page.click('#schema-save');
  await Promise.race([page.locator('#schema-status', { hasText: 'Saved' }).waitFor({ timeout: 10000 }),
                      page.locator('dialog[open]').waitFor({ timeout: 10000 })]).catch(() => {});
  const impact = await page.locator('dialog[open]').allTextContents();
  const stored = (await api('GET', `/projects/${PROJECT}/schema`)).body;
  step('saving the builder after a class change warns of nothing and keeps both', impact.length === 0
       && stored.tasks[0].classes.map((c) => c.name).join() === 'car,van,lorry,moped' && stored.fields.length === 1,
       impact.join().replace(/\s+/g, ' ').slice(0, 120));
  await page.locator('.vf-danger [data-action="archive"]').click({ timeout: 5000 });
  await page.locator('#danger-dialog[open]').waitFor({ timeout: 5000 });
  step('the dialogs of the danger zone open after a save', true, await page.textContent('#danger-dialog-title'));
  await page.keyboard.press('Escape');
  // As the steps below expect it.
  await api('DELETE', `/projects/${PROJECT}/classes/moped?delete_annotations=true`);
  await page.reload({ waitUntil: 'networkidle' });

  await page.click('#layout-classes tr[data-class="car"] button[aria-label="car colour"]');
  await page.fill('input[aria-label="car colour, hex"]', 'ff0000');
  await page.press('input[aria-label="car colour, hex"]', 'Tab');
  await page.keyboard.press('Escape');
  await page.locator('#layout-classes tr[data-class="van"] input[aria-label="van line width"]').fill('5');
  await page.locator('#layout-classes tr[data-class="van"] input[aria-label="van line width"]').dispatchEvent('change');
  await page.click('#layout-save');
  await page.locator('#layout-feedback', { hasText: 'Saved' }).waitFor();
  current = (await api('GET', `/projects/${PROJECT}/settings`)).body;
  step('Annotation layout: class colour and width saved',
       current.annotation_style.classes.car.stroke_color === '#ff0000' && current.annotation_style.classes.van.stroke_width === 5);

  await page.locator('#preannotation-form input[name="box_threshold"]').fill('0.5');
  await page.click('#preannotation-form button[type="submit"]');
  await page.locator('#preannotation-feedback', { hasText: 'Saved' }).waitFor();
  current = (await api('GET', `/projects/${PROJECT}/settings`)).body;
  step('Pre-annotation defaults saved', current.preannotation.box_threshold === 0.5);
  await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
  step('the pre-annotation dialog starts there', await page.locator('#box-threshold').inputValue() === '0.5');

  // ------------------------------------------------------------- danger zone
  const lab = (await api('POST', '/orgs', { name: 'Danger Lab' })).body.slug;
  const other = (await api('POST', '/orgs', { name: 'Danger Two' })).body.slug;
  await api('POST', '/projects', { name: DOOMED, setup_type: 'Bounding Box', classes: ['a'], org: lab });
  await page.goto(`${BASE}/projects/${DOOMED}/settings`, { waitUntil: 'networkidle' });

  await danger('visibility');
  step('Make private', (await page.locator('#visibility-text').innerText()).includes('Private'));
  await danger('visibility');
  step('Make visible to the organisation', (await page.locator('#visibility-text').innerText()).includes('Every member'));

  await danger('archive');
  step('Archive: the page says it is read-only', await page.locator('.vf-archived-banner').count() === 1);
  const refused = await api('POST', `/projects/${DOOMED}/classes`, { classes: ['b'] });
  step('an archived project refuses writes', refused.status === 409 && refused.body.error === 'archived', refused.body.detail);
  await page.goto(`${BASE}/dashboard/`, { waitUntil: 'networkidle' });
  step('it leaves the dashboard', await page.locator(`.project-card[data-project="${DOOMED}"]`).count() === 0);
  await page.click('.dashboard-tabs a[href="/dashboard/?archived=1"]');
  await page.waitForLoadState('networkidle');
  step('and is under Archived', await page.locator(`.project-card[data-project="${DOOMED}"] .project-archived`).count() === 1);
  await page.goto(`${BASE}/annotation/${DOOMED}`, { waitUntil: 'networkidle' });
  step('the editor says it is archived', await page.locator('.vf-archived-strip').count() === 1);
  await page.goto(`${BASE}/projects/${DOOMED}/settings`, { waitUntil: 'networkidle' });
  await danger('unarchive');
  step('Unarchive', await page.locator('.vf-archived-banner').count() === 0
       && (await api('POST', `/projects/${DOOMED}/classes`, { classes: ['b'] })).status === 200);

  await page.locator('.vf-danger [data-action="transfer"]').click();
  await page.selectOption('select[name="target"]', `org:${other}`);
  await page.fill('input[name="confirm_name"]', DOOMED);
  await Promise.all([page.waitForURL(/dashboard/), page.click('#danger-confirm')]);
  current = (await api('GET', `/projects/${DOOMED}/settings`)).body;
  step('Transfer to another organisation', current.org === other, current.org);

  await page.goto(`${BASE}/projects/${DOOMED}/settings`, { waitUntil: 'networkidle' });
  await page.locator('.vf-danger [data-action="delete"]').click();
  await page.fill('input[name="confirm_name"]', 'not the name');
  await page.click('#danger-confirm');
  await page.waitForTimeout(300);
  step('Delete waits for the project name', await page.locator('#danger-dialog[open]').count() === 1
       && (await api('GET', `/projects/${DOOMED}/settings`)).status === 200);
  await page.fill('input[name="confirm_name"]', DOOMED);
  await Promise.all([page.waitForURL(/dashboard/), page.click('#danger-confirm')]);
  step('Delete', (await api('GET', `/projects/${DOOMED}/settings`)).status === 404
       && await page.locator(`.project-card[data-project="${DOOMED}"]`).count() === 0);
} catch (error) {
  step('session completed', false, String(error).split('\n')[0]);
} finally {
  // Other sessions share this account: leave its display as it found it.
  await api('DELETE', '/me/preferences').catch(() => {});
  await browser.close();
}

step('no console errors', consoleErrors.length === 0, consoleErrors.map((e) => e.text).join(' | ').slice(0, 200));
step('no page errors', pageErrors.length === 0, pageErrors.map((e) => e.text).join(' | ').slice(0, 200));
const failed = steps.filter((s) => !s.ok);
console.log(`\n${steps.length - failed.length}/${steps.length} passed`);
process.exit(failed.length ? 1 : 0);
