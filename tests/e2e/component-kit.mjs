/**
 * The component kit: every component on /dev/ui (served by serve.py only),
 * driven by keyboard alone, and axe on it. The page runs on /dev/js/.
 */
import { BASE, axe, chip, note, output, page, run, shot, step, tipText } from './feedback-lib.mjs';
import { png } from './png.mjs';
import { settled, visit } from './waits.mjs';

await run(async () => {
  await visit(page, `${BASE}/dev/ui`);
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
  await settled(page);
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

  // ------------------------------------------------------------ rating
  await page.locator('#kit-rating [data-value="4"]').click();
  step('rating: a number is picked, and only the first has an id',
       (await output('kit-rating-out')) === '4'
       && (await page.$$eval('#kit-rating button[id]', (all) => all.map((b) => b.id).join())) === 'kit-quality',
       await page.$$eval('#kit-rating button', (all) => all.map((b) => b.id).join()));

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
  await note('Exported COCO').waitFor({ state: 'detached' });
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
    ['silent', { kind: 'silent', queued: 1 }, 'No answer · will retry · 1 queued'],
    ['waiting', { kind: 'waiting', queued: 1 }, 'Not saved · will retry · 1 queued'],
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
  step('save chip: eight states', wrong.length === 0, wrong.join(', '));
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
});
