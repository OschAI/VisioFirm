/**
 * The keyboard in the image editor, end to end in a real browser and with the
 * keyboard alone: keys of their own for classes, shortcuts a person changes,
 * the command palette, attribute mode, the labelling guide and the History
 * pane, beside what must go on working: typing, the digits, AltGr and layouts
 * other than QWERTY.
 *
 * Expects `tests/e2e/serve.py` running, with the accounts `pwuser` and `mate`.
 * VF_SHOTS names a folder
 * for screenshots. Any console error, page error or request that fails without
 * being asked to fails the run.
 */
import {
    axe, BASE, call, clearFocus, dialogOpen, editor, finish, layoutKey, login, openEditor,
    press, refused, RUN, shownKey, snap, step, tabTo, watch,
} from './keyboard-lib.mjs';
import { eventually, nothingFor, settled, visit } from './waits.mjs';

const PROJECT = `Keys${RUN}`;
const CLASSES = ['car', 'van', 'truck', 'bus', 'bicycle', 'motorcycle', 'person', 'dog', 'sign', 'traffic light', 'bench', 'kite'];

const owner = await login('pwuser');
const mate = await login('mate');

try {
    // --------------------------------------------------------------- setup
    await call(owner, 'PUT', '/me/shortcuts', { shortcuts: {} });
    const org = (await call(owner, 'POST', '/orgs', { name: `Keys Lab ${RUN}` })).slug;
    await call(owner, 'PUT', `/orgs/${org}/members`, { username: 'mate', role: 'editor' });
    await call(owner, 'POST', '/projects', {
        name: PROJECT, upload_id: null, org, setup_type: 'Multi-task',
        tasks: [{ key: 'objects', name: 'Objects', type: 'box', classes: CLASSES },
                { key: 'weather', name: 'Weather', type: 'classification', classes: ['sunny', 'rainy'] }],
    });
    await owner.evaluate(async (name) => {
        const form = new FormData();
        for (let i = 0; i < 3; i++) {
            const canvas = Object.assign(document.createElement('canvas'), { width: 960, height: 640 });
            const g = canvas.getContext('2d');
            g.fillStyle = `hsl(${200 + i * 30} 25% 75%)`;
            g.fillRect(0, 0, 960, 640);
            for (const [colour, x, y, width, height] of [
                ['#b4472e', 120, 160, 160, 110], ['#7b5ea7', 380, 220, 120, 90], ['#2e6bb4', 620, 340, 180, 140]]) {
                g.fillStyle = colour;
                g.fillRect(x, y, width, height);
            }
            form.append('files', await new Promise((done) => canvas.toBlob(done, 'image/png')), `street_${i + 1}.png`);
        }
        await fetch(`/api/v1/projects/${name}/images`, { method: 'POST', body: form });
    }, PROJECT);
    const schema = await call(owner, 'GET', `/projects/${PROJECT}/schema`);
    const car = schema.tasks[0].classes.find((c) => c.name === 'car');
    car.attributes = [
        { key: 'occluded', type: 'bool', hotkey: '1' },
        { key: 'colour', type: 'select', options: ['red', 'blue', 'white'], hotkey: '2' },
        { key: 'quality', type: 'rating', min: 1, max: 5 },
        { key: 'plate', type: 'text' },
    ];
    schema.fields = [{ key: 'reviewed', type: 'bool', hotkey: 'shift+1' }];
    delete schema.version;
    const applied = await call(owner, 'PUT', `/projects/${PROJECT}/schema`, { document: schema });
    step('a project with attributes, a field and two tasks', Boolean(applied.version ?? applied.document), JSON.stringify(applied).slice(0, 300));
    const images = (await eventually(() => call(owner, 'GET', `/projects/${PROJECT}/images/page?limit=10`),
        (p) => p.items?.length === 3)).items;
    for (const image of images.slice(0, 2)) {
        await call(owner, 'PUT', `/projects/${PROJECT}/images/${image.filename}/annotations`, {
            draft: true, annotations: [
                { label: 'car', task: 'objects', bbox: [120, 160, 160, 110] },
                { label: 'van', task: 'objects', bbox: [380, 220, 120, 90] },
                { label: 'car', task: 'objects', bbox: [620, 340, 180, 140] },
            ],
        });
    }

    // ------------------------------------------------ a class's own key, in Tasks & fields
    await visit(owner, `${BASE}/projects/${PROJECT}/settings#schema`);
    const keyOf = (name) => `[aria-label^="Change the key of ${name}"]`;
    await owner.waitForSelector(keyOf('kite'));
    step('every class shows its key: its place for the first nine, none after',
        (await owner.locator(keyOf('car')).textContent()) === '1' && /Key/.test(await owner.locator(keyOf('kite')).textContent()));
    await owner.locator(keyOf('kite')).focus();
    await press(owner, 'Enter');
    step('its key is asked for in a dialog', await dialogOpen(owner, 'dialog.vf-record'));
    refused.add(`PUT /api/v1/projects/${PROJECT}/schema`);
    await press(owner, 's', 'Enter');
    const why = await eventually(() => owner.locator('.vf-record .vf-dialog__error').textContent());
    step('a key the editor uses is refused with the reason', /Select/.test(why), why);
    await snap(owner, 'class-key-refused');
    await axe(owner, 'the key dialog', 'dialog.vf-record');
    await press(owner, 'q', 'Enter');
    // Closed, the dialog hands the focus back: until then it would take it from the next control.
    await settled(owner);
    step('a free letter is taken, and the focus comes back',
        (await owner.locator(keyOf('kite')).textContent()).trim() === 'Q', await owner.locator(keyOf('kite')).textContent());
    await owner.locator(keyOf('bench')).focus();
    await press(owner, 'Enter', 'Shift+Digit2', 'Enter');
    await settled(owner);
    await owner.locator(keyOf('sign')).focus();
    await press(owner, 'Enter', 'Shift+Digit1', 'Enter');
    const clash = await eventually(() => owner.locator('.vf-record .vf-dialog__error').textContent());
    step('a key an item field has is refused', /reviewed/i.test(clash), clash);
    await press(owner, 'Escape');
    await settled(owner);
    refused.delete(`PUT /api/v1/projects/${PROJECT}/schema`);
    step('its tooltip leaves the name of the class to be read', await owner.evaluate((key) => {
        const tip = document.querySelector('#vf-tip:popover-open')?.getBoundingClientRect();
        const row = document.querySelector(key).closest('.vf-outline-class');
        const name = document.createRange();
        name.selectNodeContents([...row.querySelectorAll('*')].find((node) => node.childElementCount === 0 && node.textContent.trim() === 'sign'));
        const text = name.getBoundingClientRect();
        return tip !== undefined && (tip.right <= text.left || tip.left >= text.right || tip.bottom <= text.top || tip.top >= text.bottom);
    }, keyOf('sign')));
    await snap(owner, 'class-keys');
    await owner.locator('#schema-save').focus();
    await press(owner, 'Enter');
    const keyed = await eventually(() => call(owner, 'GET', `/projects/${PROJECT}/schema`),
        (doc) => doc.tasks[0].classes.some((c) => c.hotkey === 'q'));
    step('the keys are stored with the classes', keyed.tasks[0].classes.find((c) => c.name === 'bench').hotkey === 'shift+2');

    // --------------------------------------------------------- the labelling guide
    await call(owner, 'PUT', `/projects/${PROJECT}/guide`, {
        guide: '# Cars\n\nBox the whole car, mirrors included.\n\n- Parked cars count\n- Toy cars do not\n\n# Vans\n\nA van has no rear windows.',
    });
    await openEditor(mate, PROJECT);
    step('the guide opens by itself on the first visit', await eventually(() => dialogOpen(mate, 'dialog.vf-guide')));
    step('with its headings and lists', (await mate.locator('.vf-guide__body h3').count()) === 2
        && (await mate.locator('.vf-guide__body li').count()) === 2);
    await snap(mate, 'guide-first-visit');
    await axe(mate, 'the guide', 'dialog.vf-guide');
    await press(mate, 'Enter');
    step('Enter on the text acknowledges nothing', await dialogOpen(mate, 'dialog.vf-guide'));
    await press(mate, 'Escape');
    step('Esc puts it off, and the button keeps its mark', !(await dialogOpen(mate, 'dialog.vf-guide'))
        && await mate.locator('#guide-btn.is-unread').count() === 1);
    await press(mate, 'ArrowRight');
    await settled(mate);
    step('the next image does not bring it back on the same visit', !(await dialogOpen(mate, 'dialog.vf-guide')));
    await clearFocus(mate);
    await press(mate, 'Shift+G');
    await eventually(() => dialogOpen(mate, 'dialog.vf-guide'));
    step('Shift+G opens it, and Tab reaches "I have read it"', await tabTo(mate, 'dialog.vf-guide .vf-btn--primary'));
    await press(mate, 'Enter');
    const ack = await eventually(() => call(mate, 'GET', `/projects/${PROJECT}/guide`), (g) => g.acknowledged);
    step('which the server records', ack.acknowledged && ack.acknowledged_version === 1, JSON.stringify(ack));
    step('and the mark goes', await eventually(() => mate.locator('#guide-btn.is-unread').count().then((n) => n === 0)));
    await openEditor(mate, PROJECT);
    step('a read guide stays closed on the next visit', !(await dialogOpen(mate, 'dialog.vf-guide')));
    await call(owner, 'PUT', `/projects/${PROJECT}/guide`, { guide: '# Cars\n\nBox the whole car, mirrors **excluded**.' });
    await mate.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    step('a change of the guide opens it again', await eventually(() => dialogOpen(mate, 'dialog.vf-guide')));
    step('and says that it changed', await mate.locator('.vf-guide__new').isVisible()
        && (await mate.locator('.vf-guide__body strong').textContent()) === 'excluded');
    await snap(mate, 'guide-changed');
    await tabTo(mate, 'dialog.vf-guide .vf-btn--primary');
    await press(mate, 'Enter');
    await eventually(() => call(mate, 'GET', `/projects/${PROJECT}/guide`), (g) => g.acknowledged);
    await openEditor(owner, PROJECT);
    const stage = await owner.locator('#labeling-canvas').boundingBox();
    step('the canvas fills the editor', stage.width > 700 && stage.height > 500, JSON.stringify(stage));
    step('its author is not asked to read it', !(await dialogOpen(owner, 'dialog.vf-guide')));

    // ----------------------------------------------------------- classes by key
    const page = owner;
    const unhandled = await page.evaluate(async () => (await import('/dev/js/ui/keyboard/actions.js')).unhandledActions());
    step('every action of the list does something in the image editor', unhandled.length === 0, unhandled.join(', '));
    const count = async () => (await editor(page)).labels.length;
    await page.evaluate(async () => {
        const { select } = (await import('/dev/js/editor.js')).editor;
        select(null);
    });
    await press(page, 'q');
    step('a letter picks its class', (await editor(page)).selectedClass === 'kite', JSON.stringify(await editor(page)));
    const inView = () => page.evaluate(() => {
        const strip = document.querySelector('#class-tags-container').getBoundingClientRect();
        const [tag, ...others] = document.querySelectorAll('#class-tags-container :is(.selected, .highlighted)');
        const box = tag.getBoundingClientRect();
        return !others.length && tag.dataset.class === 'kite' && box.top >= strip.top + 4 && box.bottom <= strip.bottom - 4;
    });
    step('and is scrolled into view, the only one marked', await inView());
    await page.setViewportSize({ width: 1280, height: 720 });
    step('where it stays in a smaller window', await eventually(inView));
    await page.setViewportSize({ width: 1440, height: 900 });
    await press(page, 'Shift+Digit2');
    step('so does Shift with a digit', (await editor(page)).selectedClass === 'bench');
    await press(page, 'Digit3');
    step('1 to 9 pick the first nine as before', (await editor(page)).selectedClass === 'truck');
    step('each class shows its key', (await shownKey(page, 'kite')) === 'Q' && (await shownKey(page, 'bench')) === 'Shift+2'
        && (await shownKey(page, 'truck')) === '3' && await page.locator('.class-tag[data-class="traffic light"] .vf-keys').count() === 0);
    await press(page, 'Shift+Digit1');
    step('Shift+1 is still the item field', await eventually(() => page.evaluate(() =>
        document.querySelector('.ma-field[data-field="reviewed"] input')?.checked ?? false)));
    await snap(page, 'class-bar');

    // ------------------------------------------------- other layouts, and typing
    await layoutKey(page, { key: '&', code: 'Digit1' });
    step('AZERTY: the 1 key picks the first class without Shift', (await editor(page)).selectedClass === 'car');
    await layoutKey(page, { key: '2', code: 'Digit2', shiftKey: true });
    step('AZERTY: Shift with the 2 key is Shift+2, not 2', (await editor(page)).selectedClass === 'bench');
    await layoutKey(page, { key: 'q', code: 'KeyA' });
    step('AZERTY: Q is where the layout has it', (await editor(page)).selectedClass === 'kite');
    await layoutKey(page, { key: '\u0439', code: 'KeyQ' });
    step('a Cyrillic layout falls back to the key pressed', (await editor(page)).selectedClass === 'kite');
    await press(page, 'Digit3');
    await page.evaluate(() => {
        const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, key: 'q', code: 'KeyQ', modifierAltGraph: true, ctrlKey: true, altKey: true });
        document.body.dispatchEvent(event);
    });
    step('AltGr types a character, it is no Ctrl+Alt', (await editor(page)).selectedClass === 'kite');
    await press(page, 'Digit3', '/');
    step('/ goes to the class search', await page.evaluate(() => document.activeElement?.id === 'class-search-input'));
    await page.keyboard.type('qr1');
    const typed = await editor(page);
    step('typing there is only typing', typed.selectedClass === 'truck'
        && (await page.locator('#class-search-input').inputValue()) === 'qr1');
    await press(page, 'Escape');
    await settled(page);
    await page.locator('.ma-rail-btn[data-pane="comments"]').focus();
    await press(page, 'Enter');
    await page.locator('#comment-body').focus();
    const before = await editor(page);
    await page.keyboard.type('q a s 3 r');
    const after = await editor(page);
    step('and so is a comment', before.mode === after.mode && before.selectedClass === after.selectedClass
        && (await page.locator('#comment-body').inputValue()) === 'q a s 3 r');
    await page.locator('#comment-body').fill('');
    await clearFocus(page);
    await press(page, 'Alt+Digit2');
    step('Alt+2 switches the task, and its classes come with it', (await editor(page)).task === 'weather');
    await press(page, 'Alt+Digit1');
    step('Alt+1 comes back', (await editor(page)).task === 'objects');

    // ------------------------------------------------------------- the palette
    // A task switch selects its first object, and a class picked then relabels it.
    await press(page, 'Control+a', 'r', 'Control+k');
    step('Ctrl+K opens the palette with the focus in its field',
        await page.evaluate(() => document.activeElement?.matches('dialog:modal .vf-palette__input') ?? false));
    const options = await page.locator('.vf-palette__item').allTextContents();
    step('it lists every class and what the task can do', CLASSES.every((name) => options.some((o) => o.startsWith(name)))
        && options.some((o) => o.startsWith('Undo')) && !options.some((o) => o.startsWith('Brush')), options.join('|').slice(0, 300));
    step('with the key of each', options.some((o) => /^Rectangle.*R$/.test(o)) && options.some((o) => /^kite.*Q$/.test(o)));
    await snap(page, 'palette');
    await axe(page, 'the palette', 'dialog.vf-palette');
    await page.keyboard.type('trlg');
    step('a few letters find a class without a key',
        (await page.locator('.vf-palette__item[aria-selected="true"]').textContent()).startsWith('traffic light'));
    await snap(page, 'palette-search');
    const active = await page.evaluate(() => {
        const input = document.querySelector('.vf-palette__input');
        return document.getElementById(input.getAttribute('aria-activedescendant'))?.getAttribute('aria-selected');
    });
    step('the field names the active option to a screen reader', active === 'true');
    await press(page, 'Enter');
    step('Enter picks it', await eventually(async () => (await editor(page)).selectedClass === 'traffic light'));
    await press(page, 'Control+k');
    await page.keyboard.type('zoom');
    const first = await page.locator('.vf-palette__item[aria-selected="true"]').textContent();
    await press(page, 'ArrowDown');
    const second = await page.locator('.vf-palette__item[aria-selected="true"]').textContent();
    await press(page, 'ArrowUp', 'ArrowUp');
    const last = await page.locator('.vf-palette__item[aria-selected="true"]').textContent();
    step('the arrows move, and wrap', first !== second && last !== first, `${first} / ${second} / ${last}`);
    await press(page, 'Tab', 'Tab', 'Tab');
    step('the focus stays inside', await page.evaluate(() => document.activeElement?.closest('dialog:modal') !== null
        || document.activeElement === document.body));
    await press(page, 'Escape');
    await settled(page);
    await page.locator('#grid-btn').focus();
    await press(page, 'Control+k');
    await page.keyboard.type('nothing like this');
    step('what matches nothing says so', /Nothing matches/.test(await page.locator('.vf-palette__list').textContent()));
    await press(page, 'Enter');
    step('and Enter does nothing', await dialogOpen(page, 'dialog.vf-palette'));
    await press(page, 'Escape');
    await settled(page);
    step('Esc closes it, and the focus goes back', await page.evaluate(() => document.activeElement?.id === 'grid-btn'));
    await page.locator('#comment-body').focus();
    await press(page, 'Control+k');
    step('it opens from a text field too', await dialogOpen(page, 'dialog.vf-palette'));
    await page.keyboard.type('toggle grid');
    await press(page, 'Enter');
    step('and runs an action', await eventually(async () => (await editor(page)).grid));
    await clearFocus(page);
    await press(page, 'g');
    await press(page, '?');
    step('? opens the shortcuts card', await page.locator('#shortcuts-card').isVisible());
    await snap(page, 'shortcuts-card');
    await axe(page, 'the shortcuts card', '.shortcuts-sidebar');
    await press(page, 'Escape');
    await settled(page);

    // ------------------------------------------------------------ attribute mode
    await clearFocus(page);
    await press(page, 'Space');
    const fitted = await editor(page);
    await press(page, 'a');
    step('A enters attribute mode on the first object', await page.locator('.vf-attr-mode').isVisible()
        && /car #1.*1 of 3/.test((await page.locator('.vf-attr-mode__head').textContent()).replace(/\s+/g, ' ')),
        await page.locator('.vf-attr-mode').textContent().catch(() => 'no bar'));
    await settled(page);
    step('the view goes to it', (await editor(page)).zoom > fitted.zoom * 1.2, `${fitted.zoom} -> ${(await editor(page)).zoom}`);
    await press(page, 'Digit1');
    step('a digit turns a yes or no', (await editor(page)).selected.attributes.occluded === true);
    await press(page, 'Digit2');
    step('a choice asks for its value', /red.*blue.*white/.test(await page.locator('.vf-attr-mode__row').textContent()));
    await snap(page, 'attribute-mode-choice');
    await axe(page, 'attribute mode', '.vf-attr-mode');
    await press(page, 'Digit2');
    step('which the next digit picks', (await editor(page)).selected.attributes.colour === 'blue');
    await press(page, 'Digit3', 'Digit4');
    step('a rating too', (await editor(page)).selected.attributes.quality === 4, JSON.stringify((await editor(page)).selected));
    await press(page, 'Digit4');
    await page.keyboard.type('AB 123');
    await press(page, 'Enter');
    step('a text is typed in the form, and Enter comes back', (await editor(page)).selected.attributes.plate === 'AB 123'
        && await page.evaluate(() => document.activeElement === document.body));
    step('and the bar shows it', /AB 123/.test(await page.locator('.vf-attr-mode__row').textContent()));
    await snap(page, 'attribute-mode');
    await press(page, 'Tab');
    step('Tab goes to the next object', /van #1/.test(await page.locator('.vf-attr-mode__head').textContent()));
    step('one without attributes says so', /no attributes/.test(await page.locator('.vf-attr-mode__row').textContent()));
    await press(page, 'Digit3');
    step('where a digit relabels nothing', (await editor(page)).labels.join() === 'car,van,car');
    await press(page, 'Tab', 'Tab');
    step('after the last comes the first', /car #1/.test(await page.locator('.vf-attr-mode__head').textContent()));
    await press(page, 'Shift+Tab');
    step('Shift+Tab goes back', /car #2/.test(await page.locator('.vf-attr-mode__head').textContent()));
    await press(page, 'ArrowRight');
    await eventually(async () => (await editor(page)).index === 1);
    step('the mode goes on with the next image', await eventually(async () =>
        /1 of 3/.test(await page.locator('.vf-attr-mode__head').textContent())));
    await press(page, 'ArrowLeft');
    await eventually(async () => (await editor(page)).index === 0);
    // The index moves at once, the image when it is read: both have three objects.
    await eventually(async () => (await editor(page)).image === fitted.image);
    await eventually(async () => /1 of 3/.test(await page.locator('.vf-attr-mode__head').textContent()));
    await press(page, 'Digit2', 'Escape');
    step('Esc first leaves the choice', await page.locator('.vf-attr-mode').isVisible()
        && /Occluded/.test(await page.locator('.vf-attr-mode__row').textContent()));
    await press(page, 'Escape');
    step('then the mode', await page.locator('.vf-attr-mode').count() === 0);
    const left = await editor(page);
    step('and the whole image is back', Math.abs(left.zoom - left.fit) < 1e-6, `${left.zoom} ${left.fit}`);
    await press(page, 'Alt+Digit1');
    step('Alt+1 sets the attribute outside the mode as before', (await editor(page)).selected.attributes.occluded === false);

    // --------------------------------------------------------------- the history
    await press(page, 'Control+d');
    await press(page, 'Delete');
    await clearFocus(page);
    await press(page, 'Shift+H');
    const entries = () => page.locator('.ma-step').evaluateAll((all) => all.map((e) => ({
        text: e.querySelector('.ma-step__text').textContent, now: e.classList.contains('is-now'), undone: e.classList.contains('is-undone'),
    })));
    let list = await eventually(entries, (found) => found.length > 3);
    step('Shift+H lists what was done, newest first', list[0].text === 'Deleted car' && list[1].text === 'Added car' && list[0].now,
        JSON.stringify(list.slice(0, 4)));
    step('an attribute says which', ['occluded', 'colour', 'quality', 'plate'].every((key) => list.some((e) => e.text === `Set ${key} on car`))
        && !list.some((e) => e.text.startsWith('Changed')), JSON.stringify(list));
    step('it ends where the image was opened', list.at(-1).text === 'Opened');
    step('the saves are in the same pane', await eventually(async () =>
        (await page.locator('.ma-save').count()) >= 1 && /Saved a draft/.test(await page.locator('.ma-saves').textContent())));
    await axe(page, 'the History pane', '#pane-history');
    const full = await count();
    await page.locator('.ma-step').nth(1).focus();
    await press(page, 'Enter');
    await eventually(count, (n) => n === full + 1);
    list = await entries();
    step('an entry goes back to its state, and what is undone stays listed', (await count()) === full + 1
        && list[0].undone && list[1].now, JSON.stringify(list.slice(0, 3)));
    step('the focus stays on it', await page.evaluate(() => document.activeElement?.classList.contains('is-now') ?? false));
    await page.locator('.ma-step').last().focus();
    await press(page, 'Enter');
    await settled(page);
    await snap(page, 'history');
    list = await entries();
    step('the first one undoes everything', list.at(-1).now && list.slice(0, -1).every((e) => e.undone));
    await press(page, 'Control+y');
    await settled(page);
    step('Ctrl+Y does one again', (await entries()).at(-2).now);
    await page.locator('.ma-step').first().focus();
    await press(page, 'Enter');
    step('and the last entry all of them', await eventually(async () => (await entries())[0].now) && (await count()) === full);
    // Slowly, with the mouse, while the selected object's glow redraws the canvas.
    const entry = await page.locator('.ma-step').nth(2).boundingBox();
    await page.mouse.move(entry.x + 20, entry.y + entry.height / 2);
    await page.mouse.down();
    await nothingFor(400);
    await page.mouse.up();
    step('a slow click lands too', await eventually(async () => (await entries())[2].now));
    await page.locator('.ma-step').first().focus();
    await press(page, 'Enter');
    await eventually(async () => (await entries())[0].now);
    await press(page, 'Control+z');
    await eventually(async () => (await entries())[1].now);
    // Undo selects nothing: the person picks what to copy.
    await page.evaluate(async () => {
        const { editor: g } = await import('/dev/js/editor.js');
        g.select(g.annotations.at(-1));
    });
    await press(page, 'Control+d');
    list = await eventually(entries, (found) => found[0].now);
    step('a new edit takes the place of what was undone', list[0].now && !list.some((e) => e.undone), JSON.stringify(list.slice(0, 3)));
    await clearFocus(page);
    await press(page, 'Control+Shift+S');
    step('a save is listed as it lands', await eventually(async () => /Approved/.test(await page.locator('.ma-saves').textContent())));

    // ------------------------------------------------------ shortcuts of one's own
    const settings = await owner.context().newPage();
    watch(settings, 'pwuser settings');
    await visit(settings, `${BASE}/settings/shortcuts`);
    await snap(settings, 'shortcuts-settings');
    await axe(settings, 'the shortcuts page', '.vf-settings');
    const row = (id) => settings.locator(`[data-shortcut="${id}"]`);
    const changeKey = async (id, ...keys) => {
        // The dialog before hands the focus back to its own row first.
        await settled(settings);
        await row(id).locator('.vf-shortcut__change').focus();
        await press(settings, 'Enter', ...keys, 'Enter');
    };
    await changeKey('tool.rect', 'w');
    step('an action takes another key', await eventually(async () =>
        (await row('tool.rect').locator('.vf-shortcut__keys').textContent()) === 'W'));
    // The key is in the list a moment before the dialog closes.
    step('the focus comes back to its row', await eventually(() => settings.evaluate(() =>
        document.activeElement?.closest('[data-shortcut]')?.dataset.shortcut === 'tool.rect')));
    await press(page, 's', 'w');
    step('an editor already open follows at once', await eventually(async () => {
        await press(page, 'w');
        return (await editor(page)).mode === 'rect';
    }));
    await press(page, 's', 'r');
    step('where the old key does nothing', (await editor(page)).mode === 'select');
    step('its tooltip has the new one', (await page.locator('#rect-mode').getAttribute('data-tip-kbd')) === 'w');
    refused.add('PATCH /api/v1/me/shortcuts');
    await changeKey('view.grid', 'p');
    const taken = await eventually(() => settings.locator('.vf-record .vf-dialog__error').textContent());
    step('a key another tool has is refused by name', /P is already .*Polygon/.test(taken), taken);
    await snap(settings, 'shortcut-conflict');
    await axe(settings, 'the conflict', 'dialog.vf-record');
    step('and Tab reaches the way out', await tabTo(settings, '.vf-record__way .vf-btn'));
    await press(settings, 'Enter');
    step('which takes it from the other', await eventually(async () =>
        (await row('view.grid').locator('.vf-shortcut__keys').textContent()) === 'P'
        && (await row('tool.polygon').locator('.vf-shortcut__keys').textContent()) === 'No key'));
    await changeKey('view.grid', 'Control+w'.replace('w', 'l'));
    const browserKey = await eventually(() => settings.locator('.vf-record .vf-dialog__error').textContent());
    step('a key of the browser is refused', /browser/.test(browserKey), browserKey);
    await press(settings, 'Digit4', 'Enter');
    step('a digit too', /Digits/.test(await eventually(() => settings.locator('.vf-record .vf-dialog__error').textContent(),
        (t) => /Digits/.test(t))));
    await press(settings, 'Escape');
    await changeKey('tool.rect', 'q');
    await settled(settings);
    step('a key a class has is allowed, with a warning where the class wins',
        /picks .*kite/.test(await row('tool.rect').textContent()), await row('tool.rect').textContent());
    await snap(settings, 'shortcut-warning');
    await press(page, 's');
    await clearFocus(page);
    await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.select(null));
    await press(page, 'q');
    step('and the class does win', (await editor(page)).selectedClass === 'kite' && (await editor(page)).mode === 'select');
    await row('tool.rect').locator('[aria-label^="Reset"]').focus();
    await press(settings, 'Enter');
    step('one goes back to its default', await eventually(async () =>
        (await row('tool.rect').locator('.vf-shortcut__keys').textContent()) === 'R'));
    refused.delete('PATCH /api/v1/me/shortcuts');
    await settings.locator('#shortcuts-search').focus();
    await settings.keyboard.type('polygon');
    step('the list filters as you type', await settings.locator('[data-shortcut]').count() === 1);
    await settings.locator('#shortcuts-search').fill('');
    await settings.locator('#shortcuts-reset').focus();
    await press(settings, 'Enter', 'Enter');
    step('Reset all puts every key back', await eventually(async () =>
        Object.keys((await call(settings, 'GET', '/me/shortcuts')).custom).length === 0)
        && await settings.locator('#shortcuts-reset').isDisabled());
    await settings.close();
} catch (error) {
    step('the session ran to its end', false, error.stack);
} finally {
    await call(owner, 'PUT', '/me/shortcuts', { shortcuts: {} }).catch(() => null);
}

await finish();
