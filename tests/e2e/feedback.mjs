/**
 * The component kit and the feedback around saving and jobs, against the seeded
 * server (tests/e2e/serve.py):
 *
 * - every component on /dev/ui (served by serve.py only), driven by keyboard alone;
 * - the save chip and the activity tray in the image editor: a save refused,
 *   one the network lost and retried, the guard on leaving, an export that
 *   leaves the page usable, and a pre-annotation run out of GPU memory resumed
 *   on the CPU (the jobs are scripted with page.route: no model runs);
 * - every other page (dashboard, new project, project settings, Settings, the
 *   admin console, sign-in): no browser-native control or title= tooltip left,
 *   and a few of their components driven;
 * - axe on each page: no serious or critical violation.
 *
 * VF_SHOTS=<dir> saves screenshots there. Any console error, page error or
 * unexpected failed request fails the run.
 */
import { chromium } from 'playwright';
import AxeBuilder from '@axe-core/playwright';
import { mkdirSync } from 'node:fs';
import { deflateSync } from 'node:zlib';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const PROJECT = 'FeedbackKit';
const SHOTS = process.env.VF_SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const problems = [];
const steps = [];
function step(name, ok, detail = '') {
  steps.push(ok);
  console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name.padEnd(60)} ${detail}`);
}

/** A small PNG, a different colour for every seed. */
function png(seed, size = 64) {
  const table = Array.from({ length: 256 }, (_, n) => {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    return c >>> 0;
  });
  const crc = (buf) => {
    let c = 0xffffffff;
    for (const b of buf) c = table[(c ^ b) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  };
  const chunk = (type, data) => {
    const out = Buffer.alloc(12 + data.length);
    out.writeUInt32BE(data.length, 0);
    out.write(type, 4, 'ascii');
    data.copy(out, 8);
    out.writeUInt32BE(crc(out.subarray(4, 8 + data.length)), 8 + data.length);
    return out;
  };
  const header = Buffer.alloc(13);
  header.writeUInt32BE(size, 0);
  header.writeUInt32BE(size, 4);
  header[8] = 8; header[9] = 2;
  const rows = Buffer.alloc(size * (1 + size * 3));
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const at = y * (1 + size * 3) + 1 + x * 3;
      rows[at] = (seed * 60 + x * 2) & 0xff; rows[at + 1] = (y * 3) & 0xff; rows[at + 2] = 120;
    }
  }
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', header), chunk('IDAT', deflateSync(rows)), chunk('IEND', Buffer.alloc(0))]);
}

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
const page = await context.newPage();
// Responses the run asks for on purpose: a refused save, a lost one.
const expected = new Set();
page.on('console', (m) => { if (m.type() === 'error' && !/status of (404|412|422|503)/.test(m.text())) problems.push(`console: ${m.text()}`); });
page.on('pageerror', (e) => problems.push(`page error: ${e.message} ${e.stack?.split('\n')[1]?.trim() ?? ''}`));
page.on('response', (r) => {
  if (r.status() >= 400 && !expected.has(r.url())) problems.push(`${r.status()} ${r.url().replace(BASE, '')}`);
});

async function shot(name, target = page) {
  if (!SHOTS) return;
  await page.waitForTimeout(400);  // let a note finish sliding in
  await target.screenshot({ path: `${SHOTS}/${name}.png` });
}

/** No serious or critical axe violation on what is on screen now. */
async function axe(name, include) {
  // Colours are measured as painted: let fade-ins finish (not the endless spinners).
  await page.evaluate(() => Promise.all(document.getAnimations()
    .filter((a) => a.effect?.getComputedTiming().iterations !== Infinity)
    .map((a) => a.finished.catch(() => null))));
  let builder = new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']);
  if (include) builder = builder.include(include);
  const { violations } = await builder.analyze();
  const bad = violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
  step(`axe: ${name}`, bad.length === 0,
       bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.map((n) => n.target.join(' ')).join(', ')}: ${v.nodes[0].any[0]?.message ?? ''}`).join('; ').slice(0, 600));
}

const tipText = () => page.evaluate(() => {
  const tip = document.getElementById('vf-tip');
  return tip?.matches(':popover-open') ? tip.textContent : null;
});
const output = (id) => page.locator(`#${id}`).textContent();
const note = (text) => page.locator('.vf-tray .vf-note', { hasText: text });
const chip = page.locator('#save-chip');

try {
  await page.goto(`${BASE}/auth/login`);
  await page.fill('input[name="identifier"]', 'pwuser');
  await page.fill('input[name="password"]', 'pw-secret');
  await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

  // =============================================================== the kit
  await page.goto(`${BASE}/dev/ui`, { waitUntil: 'networkidle' });
  await shot('kit');
  await axe('the component kit');

  // ------------------------------------------------------------- select
  const model = page.locator('.vf-sel:has(#kit-model) .vf-sel__btn');
  await model.focus();
  await page.keyboard.press('ArrowDown');
  const list = page.locator('.vf-sel:has(#kit-model) [role="listbox"]');
  step('select: ArrowDown opens the list', await list.isVisible() && (await model.getAttribute('aria-expanded')) === 'true');
  step('select: more than eight options get a filter, focused',
       await page.evaluate(() => document.activeElement?.getAttribute('aria-label') === 'Filter the options'));
  await shot('select-open');
  await page.keyboard.type('r18');
  step('select: the filter narrows the list', await list.locator('[role="option"]:visible').count() === 1);
  await page.keyboard.press('Enter');
  step('select: Enter chooses, the native select follows, focus comes back',
       (await page.inputValue('#kit-model')) === 'rtdetr-v2-r18' && (await output('kit-model-out')) === 'rtdetr-v2-r18'
       && await model.evaluate((el) => el === document.activeElement), await page.inputValue('#kit-model'));
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  step('select: a disabled option is skipped', (await page.inputValue('#kit-model')) === 'yolo11n',
       await page.inputValue('#kit-model'));
  const reason = await list.locator('[role="option"][aria-disabled="true"]').textContent();
  step('select: a disabled option says why', reason.includes('needs CUDA'), reason.trim());
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Escape');
  step('select: Escape closes and keeps the value',
       !(await list.isVisible()) && (await page.inputValue('#kit-model')) === 'yolo11n');

  const classes = page.locator('.vf-sel:has(#kit-classes)');
  await classes.locator('.vf-chipsel input[role="combobox"]').focus();
  await page.keyboard.type('bic');
  await page.keyboard.press('Enter');
  const chosen = () => page.$eval('#kit-classes', (s) => [...s.selectedOptions].map((o) => o.value).join(','));
  step('multi-select: typing filters, Enter adds a chip', (await chosen()) === 'car,person,bicycle', await chosen());
  await page.keyboard.press('Escape');
  await page.keyboard.press('Backspace');
  step('multi-select: Backspace in the empty field removes the last chip', (await chosen()) === 'car,person', await chosen());

  // ----------------------------------------------------- checkbox, radio
  step('checkbox: a parent of mixed children is indeterminate', await page.$eval('#kit-all', (c) => c.indeterminate));
  await page.focus('#kit-person');
  await page.keyboard.press('Space');
  step('checkbox: Space checks, and the parent follows',
       await page.$eval('#kit-all', (c) => c.checked && !c.indeterminate));
  await page.focus('input[name="kit-device"][value="cuda"]');
  await page.keyboard.press('ArrowRight');
  step('radio: arrows move the choice', await page.isChecked('input[name="kit-device"][value="cpu"]'));

  // ------------------------------------------------------------ tooltip
  await page.keyboard.press('Tab');
  await page.waitForFunction(() => document.getElementById('vf-tip')?.matches(':popover-open'));
  step('tooltip: shows on keyboard focus, with its shortcut', (await tipText()) === 'RectangleR', await tipText());
  step('tooltip: describes the control',
       (await page.getAttribute('#kit-tip', 'aria-describedby'))?.includes('vf-tip'));
  await shot('tooltip', page.locator('section[aria-labelledby="h-tip"]'));
  await page.keyboard.press('Escape');
  step('tooltip: Escape takes it down', (await tipText()) === null);
  await page.hover('#kit-tip-rich');
  await page.waitForFunction(() => document.getElementById('vf-tip')?.matches(':popover-open'));
  step('tooltip: the rich variant has a title', (await tipText()).startsWith('Agreement 62%'));
  await page.mouse.move(5, 5);
  step('tooltip: no title= anywhere on the page', await page.locator('[title]').count() === 0);

  // ------------------------------------------------------------ stepper
  await page.focus('#kit-step');
  await page.keyboard.press('ArrowUp');
  const stepValue = () => page.inputValue('#kit-step');
  step('stepper: ArrowUp adds a step', (await stepValue()) === '9');
  await page.keyboard.press('Shift+ArrowUp');
  step('stepper: Shift steps by ten', (await stepValue()) === '19');
  await page.keyboard.press('End');
  step('stepper: End goes to the maximum, announced', (await stepValue()) === '64'
       && (await page.getAttribute('#kit-step', 'aria-valuenow')) === '64');
  await page.fill('#kit-step', '100');
  await page.keyboard.press('Tab');
  step('stepper: a typed value out of bounds is clamped', (await stepValue()) === '64');
  step('stepper: a spinbutton, not a number input',
       (await page.getAttribute('#kit-step', 'role')) === 'spinbutton' && (await page.getAttribute('#kit-step', 'type')) === 'text');

  // --------------------------------------------------------- date range
  const dates = page.locator('#kit-date .vf-sel__btn');
  await dates.focus();
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => document.activeElement?.closest('.vf-date__pop'));
  step('date range: opens on the chosen preset', (await page.evaluate(() => document.activeElement?.getAttribute('aria-pressed'))) === 'true');
  // Tab past the presets and the month buttons to the day grid.
  for (let i = 0; i < 12 && (await page.evaluate(() => document.activeElement?.getAttribute('role'))) !== 'gridcell'; i++) {
    await page.keyboard.press('Tab');
  }
  await shot('daterange', page.locator('.vf-date__pop'));
  await page.keyboard.press('Enter');
  await page.keyboard.press('ArrowLeft');
  await page.keyboard.press('ArrowLeft');
  await page.keyboard.press('Enter');
  step('date range: arrows and Enter pick a span, focus comes back',
       (await output('kit-date-out')) !== '' && await dates.evaluate((el) => el === document.activeElement),
       await output('kit-date-out'));

  // ------------------------------------------------------------- colour
  await page.focus('#kit-colour input[type="radio"]:checked, #kit-colour input[type="radio"]');
  await page.keyboard.press('ArrowRight');
  step('colour: arrows move between swatches', /^#[0-9a-f]{6}$/.test(await output('kit-colour-out')),
       await output('kit-colour-out'));
  await page.focus('#kit-colour-button button');
  await page.keyboard.press('Enter');
  step('colour: the swatch button opens the picker', await page.locator('.vf-colour-pop').isVisible());
  await shot('colour', page.locator('.vf-colour-pop'));
  await page.keyboard.press('Escape');
  await page.locator('.vf-colour-pop').waitFor({ state: 'hidden' });
  step('colour: Escape closes the picker, focus back on the swatch',
       await page.evaluate(() => document.activeElement?.classList.contains('vf-colour__preview')));

  // ---------------------------------------------------------- file drop
  await page.focus('#kit-pick-files');
  // Playwright turns file-chooser interception on as the listener is added, without waiting for it;
  // a bare key press can overtake it, and Chromium then opens its own picker. One round trip first.
  const choosing = page.waitForEvent('filechooser');
  await page.evaluate(() => null);
  await page.keyboard.press('Enter');
  const chooser = await choosing;
  await chooser.setFiles([{ name: 'street0.png', mimeType: 'image/png', buffer: png(1) }]);
  step('file drop: Enter on "choose files" opens the picker', (await output('kit-drop-out')) === 'street0.png');

  // ------------------------------------------------------------ dialogs
  await page.focus('#kit-confirm');
  await page.keyboard.press('Enter');
  const dialog = page.locator('dialog.vf-dialog[open]');
  // The close event comes a task after the dialog loses [open]: wait for it to be gone.
  const closed = () => page.locator('dialog.vf-dialog').waitFor({ state: 'detached' });
  await dialog.waitFor();
  step('confirm: a danger dialog focuses Cancel',
       (await page.evaluate(() => document.activeElement?.textContent)) === 'Cancel');
  step('confirm: it lists what it is about', (await dialog.textContent()).includes('street2.png'));
  await shot('confirm', dialog);
  await page.keyboard.press('Escape');
  await closed();
  step('confirm: Escape cancels, focus returns to the opener',
       (await output('kit-dialog-out')) === 'cancelled' && (await page.evaluate(() => document.activeElement?.id)) === 'kit-confirm');
  await page.keyboard.press('Enter');
  await dialog.waitFor();
  await page.keyboard.press('Tab');
  await page.keyboard.press('Enter');
  await closed();
  step('confirm: Tab then Enter confirms', (await output('kit-dialog-out')) === 'confirmed');

  await page.focus('#kit-prompt');
  await page.keyboard.press('Enter');
  await dialog.waitFor();
  await page.keyboard.press('Backspace');
  await page.keyboard.press('Enter');
  step('prompt: an empty answer is refused, saying why', await dialog.isVisible()
       && (await dialog.textContent()).includes('A tag needs a name.'));
  await page.keyboard.type('v2');
  await page.keyboard.press('Enter');
  await closed();
  step('prompt: Enter answers', (await output('kit-dialog-out')) === 'renamed v2');

  // ------------------------------------------------------- tray, chip
  await page.click('#kit-error');
  const error = note('Not saved: street0.png');
  await error.waitFor();
  step('error note: incident and request ids, with copy', (await error.textContent()).includes('Incident a41f2c19 · req f3b9c0de')
       && await error.locator('.vf-ref button').count() === 1);
  await shot('error-note', page.locator('.vf-tray'));
  await page.click('#kit-note');
  await page.waitForTimeout(6500);
  step('error note: stays until dismissed', await error.isVisible());
  step('success note: goes by itself', await note('Exported COCO').count() === 0);
  await error.locator('button', { hasText: 'Retry' }).click();
  step('error note: Retry runs, and closes the note',
       (await output('kit-dialog-out')) === 'retried' && await error.count() === 0);
  await page.click('#kit-task');
  const task = page.locator('.vf-tray .vf-note[data-running]');
  await task.waitFor();
  step('task card: running, with Cancel', await task.locator('.vf-note__cancel').isVisible());
  await shot('task-card', page.locator('.vf-tray'));
  await task.locator('.vf-note__cancel').click();
  await note('Export cancelled').waitFor();
  step('task card: Cancel stops the work and says so', true);

  const states = [
    ['saved', { kind: 'clean' }, 'Saved'],
    ['dirty', { kind: 'dirty', edits: 3 }, '3 unsaved edits'],
    ['saving', { kind: 'saving' }, 'Saving…'],
    ['saved-now', { kind: 'saved', at: Date.now(), draft: false }, 'Saved · just now'],
    ['offline', { kind: 'offline', queued: 2 }, 'Offline · will retry · 2 queued'],
    ['error', { kind: 'error', reason: 'the server refused it' }, 'Not saved · Retry'],
  ];
  const wrong = [];
  for (const [name, state, text] of states) {
    await page.evaluate((s) => window.kitChip.set(s), state);
    // The label and its small print are two spans: read them as one line.
    const shown = (await chip.evaluate((el) => [...el.children].map((c) => c.textContent).filter(Boolean).join(' '))).trim();
    if (shown !== text) wrong.push(`${name}: "${shown}"`);
    await shot(`chip-${name}`, chip);
  }
  step('save chip: six states', wrong.length === 0, wrong.join(', '));
  await page.evaluate(() => window.kitChip.set({ kind: 'saved', at: Date.now(), draft: false }));
  await chip.click();
  step('save chip: a click shows the last saves', (await page.locator('.vf-save-log').textContent()).includes('Approved, 14 objects'));
  await shot('save-log', page.locator('#kit-chip').locator('..'));
  await page.keyboard.press('Escape');
  await axe('the kit with notes and the chip', '.vf-tray');

  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.evaluate(() => window.kitChip.set({ kind: 'saving' }));
  const spin = await page.$eval('#save-chip .vf-spin', (el) => getComputedStyle(el).animationDuration);
  step('reduced motion: the spinner does not spin', parseFloat(spin) < 0.01, spin);
  await page.emulateMedia({ reducedMotion: 'no-preference' });

  // ======================================================= the editor
  // A project of its own, so the other sessions' data stays as they expect it.
  expected.add(`${BASE}/api/v1/projects/${PROJECT}`);
  await page.evaluate(async ([project, files]) => {
    await fetch(`/api/v1/projects/${project}`, { method: 'DELETE' });
    const { upload_id: upload } = await (await fetch('/api/v1/uploads', { method: 'POST' })).json();
    const form = new FormData();
    for (const [name, bytes] of files) form.append('files', new Blob([new Uint8Array(bytes)], { type: 'image/png' }), name);
    await fetch(`/api/v1/uploads/${upload}/batch`, { method: 'POST', body: form });
    await fetch('/api/v1/projects', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: project, setup_type: 'Bounding Box', classes: ['car', 'person'], upload_id: upload }),
    });
  }, [PROJECT, [0, 1, 2].map((i) => [`frame${i}.png`, [...png(i, 320)]])]);

  await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
  await page.waitForSelector('#image-grid .vb-cell:not(.is-loading)');
  await axe('the image browser');
  step('editor: no title= tooltips left', await page.locator('#grid-view [title], .canvas-controls [title]').count() === 0);
  await page.locator('#image-grid .vb-cell').first().click();
  await page.waitForFunction(() => document.querySelector('.image-info-text')?.textContent.startsWith('frame'));
  await page.locator('#class-tags-container .class-tag-label').first().click();
  const canvas = await page.locator('#labeling-canvas').boundingBox();
  async function drawBox(at = 0.3) {
    await page.mouse.move(canvas.x + canvas.width * at, canvas.y + canvas.height * at);
    await page.mouse.down();
    await page.mouse.move(canvas.x + canvas.width * (at + 0.2), canvas.y + canvas.height * (at + 0.25), { steps: 8 });
    await page.mouse.up();
  }
  await drawBox();
  await page.waitForFunction(() => document.getElementById('save-chip')?.textContent.includes('1 unsaved edit'));
  step('chip: counts the edit', true, (await chip.innerText()).trim());
  await shot('editor-dirty', page.locator('.control-panel'));
  await axe('the annotation view');

  // A save the server refuses: it stays failed, says why, and Retry sends it.
  const saveUrl = `${BASE}/api/v1/projects/${PROJECT}/images/frame0.png/annotations`;
  expected.add(saveUrl);
  await page.route(saveUrl, (route) => route.fulfill({
    status: 422, contentType: 'application/json', headers: { 'X-Request-ID': 'c0ffee12aa34bb56' },
    body: JSON.stringify({ detail: 'Annotation 1 is outside the image.', code: 'invalid_request' }),
  }));
  await page.click('#approve-btn');
  const refused = note('Not saved: frame0.png');
  await refused.waitFor();
  step('refused save: the chip says so', (await chip.innerText()).includes('Not saved'));
  step('refused save: the note says why, with the request id',
       (await refused.textContent()).includes('outside the image') && (await refused.textContent()).includes('c0ffee12'));
  await shot('editor-refused', page);
  await page.unroute(saveUrl);
  await chip.click();
  await page.waitForFunction(() => document.getElementById('save-chip')?.textContent.includes('Saved'));
  step('refused save: the chip retries it, and it goes through', await refused.count() === 0);
  const stored = await page.evaluate(async (p) => (await (await fetch(`/api/v1/projects/${p}/images/frame0.png/annotations`)).json()).annotations.length, PROJECT);
  step('refused save: the server has it now', stored === 1, `annotations=${stored}`);
  await chip.click();
  step('chip: a click shows the image\'s last saves',
       /Approved, 1 object[\s\S]*failed/.test(await page.locator('.vf-save-log').textContent()));
  await shot('editor-save-log', page.locator('.control-panel'));
  await page.keyboard.press('Escape');

  // A busy server says when to ask again: what can be repeated is, and nobody sees it.
  const busyUrl = `${BASE}/api/v1/projects/${PROJECT}/settings`;
  expected.add(busyUrl);
  const asked = { GET: 0, PATCH: 0 };
  await page.route(busyUrl, (route) => {
    const method = route.request().method();
    asked[method] += 1;
    return asked[method] > 1 ? route.continue() : route.fulfill({
      status: 503, headers: { 'Retry-After': '0' }, contentType: 'application/json',
      body: '{"error":"database_busy","detail":"The database is busy with another change. Try again in a moment"}',
    });
  });
  const answers = await page.evaluate(async (p) => {
    const { request } = await import('/static/js/api.js');
    const read = await request('GET', `/projects/${p}/settings`);
    const saved = await request('PATCH', `/projects/${p}/settings`, { json: { description: 'kept' } });
    return [read.name.length > 0, saved.description];
  }, PROJECT).catch((error) => [String(error)]);
  step('a busy database: the page asks again and loses nothing', answers[0] === true && answers[1] === 'kept'
       && asked.GET === 2 && asked.PATCH === 2, JSON.stringify([answers, asked]));
  await page.unroute(busyUrl);

  // A save the network loses: queued, shown, retried when the browser is back online.
  await drawBox(0.5);
  await page.route(saveUrl, (route) => route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"Unavailable"}' }));
  await page.click('#approve-btn');
  await page.waitForFunction(() => document.getElementById('save-chip')?.textContent.includes('Offline'));
  step('lost save: queued, and the chip says so', true, (await chip.innerText()).replace(/\s+/g, ' '));
  await shot('editor-offline', page.locator('.control-panel'));
  await page.unroute(saveUrl);
  await page.evaluate(() => window.dispatchEvent(new Event('online')));
  await page.waitForFunction(() => /Saved/.test(document.getElementById('save-chip')?.textContent ?? ''));
  step('lost save: sent once the browser is back online', true);

  // Leaving with unsaved edits asks first, in VisioFirm's dialog.
  await drawBox(0.2);
  await page.locator(`a[href="/projects/${PROJECT}/settings"]:visible`).first().click();
  const leave = page.locator('dialog.vf-dialog[open]');
  await leave.waitFor();
  step('leaving with unsaved edits: VisioFirm asks first', (await leave.textContent()).includes('Leave with unsaved edits?'));
  await shot('editor-leave', leave);
  await leave.locator('button', { hasText: 'Stay' }).click();
  step('leaving: Stay keeps the page and the edit', page.url().includes(`/annotation/${PROJECT}`)
       && (await chip.innerText()).includes('1 unsaved edit'));
  await page.click('#approve-btn');
  await page.waitForFunction(() => /Saved/.test(document.getElementById('save-chip')?.textContent ?? ''));

  // Someone else saves the image meanwhile: the next save is refused, not written over theirs.
  await page.evaluate(async (p) => {
    const url = `/api/v1/projects/${p}/images/frame0.png/annotations`;
    const { annotations } = await (await fetch(url)).json();
    const keep = annotations.map(({ label, type, bbox }) => ({ label, type, bbox }));
    keep.push({ label: 'person', type: keep[0].type, bbox: [4, 4, 30, 40] });
    await fetch(url, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ annotations: keep }) });
  }, PROJECT);
  await drawBox(0.6);
  await page.click('#approve-btn');
  const conflict = note('Not saved: someone changed frame0.png');
  await conflict.waitFor();
  step('conflict: refused (412), the edit kept, Compare & merge offered',
       (await conflict.textContent()).includes('kept in this tab')
       && await conflict.locator('button', { hasText: 'Compare & merge' }).count() === 1
       && await conflict.locator('button', { hasText: 'Overwrite' }).count() === 1);
  await shot('editor-conflict', page);
  await conflict.locator('button', { hasText: 'Compare & merge' }).click();
  await note('Added 1 object from their save').waitFor();
  step('conflict: the merge settles it, no stale Retry left on the chip',
       !(await chip.innerText()).includes('Not saved') && await conflict.count() === 0, (await chip.innerText()).trim());
  // Two saves of the same edits at once (a double click) still leave nothing unsaved.
  await page.dblclick('#approve-btn');
  await page.waitForFunction(() => /^Saved/.test(document.getElementById('save-chip')?.textContent ?? ''));
  await page.waitForTimeout(500);
  step('conflict: saved twice over, nothing counted unsaved', /^Saved/.test(await chip.innerText()), (await chip.innerText()).trim());
  const merged = await page.evaluate(async (p) => (await (await fetch(`/api/v1/projects/${p}/images/frame0.png/annotations`)).json()).annotations.length, PROJECT);
  step('conflict: merged, theirs and mine are both saved', merged === 5, `annotations=${merged}`);

  // ----------------------------------------------- deleting asks, in the kit
  await page.click('#viewport-btn-annotation');
  await page.locator('#image-grid .vb-cell').nth(1).hover();
  await page.locator('#image-grid .vb-cell').nth(1).locator('.vb-check').check();
  await page.click('#delete-images-btn');
  await dialog.waitFor();
  step('delete: VisioFirm confirms, naming the images', (await dialog.textContent()).includes('frame1.png'));
  await dialog.locator('button', { hasText: 'Cancel' }).click();
  await page.locator('#image-grid .vb-cell').nth(1).locator('.vb-check').uncheck();

  // ------------------------------------------------- export in the tray
  await page.click('#export-btn');
  await page.locator('.format-card[data-format="COCO"]').first().click();
  await axe('the export dialog', '#export-modal');
  await page.click('#next-export-button');
  await page.waitForSelector('#confirm-export:not([disabled])');
  const [download] = await Promise.all([page.waitForEvent('download'), page.click('#confirm-export')]);
  step('export: the dialog closes at once, the tray follows the export',
       await page.locator('#export-modal').isHidden());
  const exported = note('Exported COCO');
  await exported.waitFor();
  step('export: the file downloads, the note offers it again', download.suggestedFilename().endsWith('.zip')
       && await exported.locator('button', { hasText: 'Download' }).count() === 1, download.suggestedFilename());
  await shot('editor-exported', page.locator('.vf-tray'));
  await exported.locator('.vf-note__x').click();

  // ------------------------------- pre-annotation: out of GPU memory, resumed on CPU
  const jobs = {};
  const job = (id, fields) => ({
    id, kind: 'preannotate', target: `preannotate:${PROJECT}`, state: 'pending', progress: 0, detail: null,
    result: null, started_at: null, eta_s: null, counts: null, error_code: null, incident: null, ...fields,
  });
  const started = [];
  await page.route(`${BASE}/api/v1/projects/${PROJECT}/predictions`, async (route) => {
    const body = route.request().postDataJSON();
    started.push(body);
    const id = `job-${started.length}`;
    jobs[id] = 0;
    await route.fulfill({ status: 202, contentType: 'application/json', body: JSON.stringify(job(id, {})) });
  });
  await page.route(`${BASE}/api/v1/jobs/job-*`, async (route) => {
    const id = route.request().url().split('/').pop();
    const poll = (jobs[id] += 1);
    const counts = (done) => ({ done, total: 3, items: 'images' });
    let status;
    if (id === 'job-1') {
      status = poll < 4 ? job(id, { state: 'running', progress: 33.3, detail: '1/3 images', counts: counts(1), eta_s: 20, started_at: 1 })
        : job(id, { state: 'failed', progress: 33.3, detail: 'The GPU ran out of memory.', counts: counts(1),
                    error_code: 'cuda_oom', incident: '7b1e9c03aa52', request_id: '9be02c11d4f0' });
    } else {
      status = poll < 2 ? job(id, { state: 'running', progress: 50, counts: { done: 1, total: 2, items: 'images' } })
        : job(id, { state: 'completed', progress: 100, result: { processed: 2, skipped: 0, predictions: 5 } });
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(status) });
  });
  await page.click('#ai-preannotator-btn');
  await page.waitForSelector('#ai-preannotator-modal .pa-btn-primary:not([disabled])');
  await axe('the pre-annotation dialog', '#ai-preannotator-modal');
  await shot('preannotation-dialog', page.locator('#ai-preannotator-modal .modal-content, #ai-preannotator-modal > div').first());
  await page.click('#ai-preannotator-modal .pa-btn-primary');
  const card = page.locator('.vf-tray .vf-note[data-job="job-1"]');
  await card.locator('.vf-note__side', { hasText: '%' }).waitFor();
  step('pre-annotation: the dialog closes, a card follows the job', await page.locator('#ai-preannotator-modal').isHidden());
  const facts = await card.locator('.vf-note__meta').textContent();
  step('pre-annotation: the card counts images and the time left', facts.includes('1 / 3 images') && facts.includes('20 s left'), facts);
  await shot('preannotation-card', page.locator('.vf-tray'));
  const failed = page.locator('.vf-tray .vf-note[data-job="job-1"]:not([data-running])');
  await failed.waitFor();
  const failText = await failed.textContent();
  step('pre-annotation: the failure says where and why, with the incident',
       failText.includes('failed at image 2 / 3') && failText.includes('GPU ran out of memory') && failText.includes('Incident 7b1e9c03 · req 9be02c11')
       && await failed.locator('.vf-note__bar[aria-valuenow="33"]').count() === 1, failText.slice(0, 160));
  await shot('preannotation-oom', page.locator('.vf-tray'));
  await failed.locator('button', { hasText: 'Resume on CPU' }).click();
  await note('Added 5 proposals').waitFor();
  step('Resume on CPU: the same run again, on the CPU', started.length === 2 && started[1].device === 'cpu'
       && started[1].model === started[0].model, JSON.stringify(started.map((b) => b.device)));
  await shot('preannotation-done', page.locator('.vf-tray'));
  await note('Added 5 proposals').locator('button', { hasText: 'Review predictions' }).click();
  step('Review predictions: the grid, filtered to what needs review',
       await page.locator('.vb-filters [data-status="pre_annotated"].is-active').count() === 1);

  // A run going when the page loads is found again.
  await page.route(`${BASE}/api/v1/jobs`, (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify([job('job-9', { state: 'running', progress: 10, counts: { done: 1, total: 10, items: 'images' } })]),
  }));
  await page.reload({ waitUntil: 'networkidle' });
  await page.locator('.vf-tray .vf-note[data-job="job-9"]').waitFor();
  step('reload: a running job is shown again in the tray', true);
  await page.unrouteAll({ behavior: 'ignoreErrors' });

  // ===================================================== the video editor
  await page.goto(`${BASE}/annotation/VideoDemo`, { waitUntil: 'networkidle' });
  await page.waitForSelector('#save-chip');
  step('video editor: the save chip, and no title= tooltips', await page.locator('[title]').count() === 0,
       await page.locator('[title]').evaluateAll((all) => all.map((e) => e.outerHTML.slice(0, 120)).join(' | ')));
  await axe('the video editor');
  await shot('video-editor', page);

  // ======================================================= every other page
  /** No browser-native control or title= tooltip on screen, and axe is clean. */
  async function sweep(name, path, ready) {
    await page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });
    if (ready) await page.locator(ready).first().waitFor();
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
  await page.goto(`${BASE}/admin/users`, { waitUntil: 'networkidle' });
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
  await page.goto(`${BASE}/admin/incidents`, { waitUntil: 'networkidle' });
  const period = page.getByRole('button', { name: /^Period:/ });
  step('incidents: the period reads Last 14 days', (await period.innerText()).includes('Last 14 days'));
  await period.click();
  await page.getByRole('button', { name: 'Last 7 days' }).click();
  await page.waitForFunction(() => document.querySelector('.adm-head .vf-sel__value')?.textContent === 'Last 7 days');
  step('incidents: a preset changes the period', true);
  await shot('page-admin-incidents');

  // The message after a redirect is a note in the tray, and leaves the address.
  await page.goto(`${BASE}/dashboard/?flash=success&message=${encodeURIComponent('Signed in from the sweep')}`, { waitUntil: 'networkidle' });
  await note('Signed in from the sweep').waitFor();
  step('a redirect message is a tray note', !page.url().includes('flash='), page.url().replace(BASE, ''));

  // The sign-in page, signed out.
  const guestContext = await browser.newContext();
  const guest = await guestContext.newPage();
  await guest.goto(`${BASE}/auth/login?flash=error&message=${encodeURIComponent('Invalid username/email or password')}`, { waitUntil: 'networkidle' });
  await guest.locator('.vf-tray .vf-note--error', { hasText: 'Invalid username' }).waitFor();
  const guestNative = await guest.locator('body [title], select:not(.vf-sel__native)').count();
  const guestAxe = (await new AxeBuilder({ page: guest }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze())
    .violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
  step('sign-in: a refused sign-in is an error note; axe clean', guestNative === 0 && guestAxe.length === 0,
       guestAxe.map((v) => v.id).join(', '));
  await guestContext.close();
} catch (error) {
  step('ran without throwing', false, error.message.split('\n')[0]);
}

console.log('\n--- problems ---\n' + (problems.join('\n') || '  none'));
const failedSteps = steps.filter((ok) => !ok).length;
console.log(`\nRESULT: ${steps.length - failedSteps}/${steps.length} steps passed, ${problems.length} problems`);
await browser.close();
process.exit(failedSteps || problems.length ? 1 : 0);
