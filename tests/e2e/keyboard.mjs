/**
 * The keyboard in both editors, end to end in a real browser and with the
 * keyboard alone: keys of their own for classes, shortcuts a person changes,
 * the command palette, attribute mode, the labelling guide and the History
 * pane, beside what must go on working: typing, the digits, AltGr and layouts
 * other than QWERTY.
 *
 * Expects `tests/e2e/serve.py` running, with the accounts `pwuser` and `mate`
 * and its video projects VideoTracks and FieldsVideo. VF_SHOTS names a folder
 * for screenshots. Any console error, page error or request that fails without
 * being asked to fails the run.
 */
import {
    axe, BASE, browser, call, clearFocus, dialogOpen, editor, eventually, finish, layoutKey, login, openEditor, openVideo,
    press, refused, RUN, shownKey, snap, step, tabTo, watch,
} from './keyboard-lib.mjs';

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
    await owner.goto(`${BASE}/projects/${PROJECT}/settings#schema`, { waitUntil: 'networkidle' });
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
    await eventually(async () => !(await dialogOpen(owner, 'dialog.vf-record')));
    step('a free letter is taken, and the focus comes back',
        (await owner.locator(keyOf('kite')).textContent()).trim() === 'Q', await owner.locator(keyOf('kite')).textContent());
    await owner.locator(keyOf('bench')).focus();
    await press(owner, 'Enter', 'Shift+Digit2', 'Enter');
    await eventually(async () => !(await dialogOpen(owner, 'dialog.vf-record')));
    await owner.locator(keyOf('sign')).focus();
    await press(owner, 'Enter', 'Shift+Digit1', 'Enter');
    const clash = await eventually(() => owner.locator('.vf-record .vf-dialog__error').textContent());
    step('a key an item field has is refused', /reviewed/i.test(clash), clash);
    await press(owner, 'Escape');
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
    await mate.waitForTimeout(500);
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
    await mate.waitForTimeout(600);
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
    await owner.waitForTimeout(500);
    step('its author is not asked to read it', !(await dialogOpen(owner, 'dialog.vf-guide')));

    // ----------------------------------------------------------- classes by key
    const page = owner;
    const unhandled = await page.evaluate(async () => (await import('/static/js/actions.js')).unhandledActions());
    step('every action of the list does something in the image editor', unhandled.length === 0, unhandled.join(', '));
    const count = async () => (await editor(page)).labels.length;
    await page.evaluate(async () => {
        const { setSelectedAnnotation } = await import('/static/js/globals.js');
        setSelectedAnnotation(null);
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
    await page.locator('#grid-btn').focus();
    await press(page, 'Control+k');
    await page.keyboard.type('nothing like this');
    step('what matches nothing says so', /Nothing matches/.test(await page.locator('.vf-palette__list').textContent()));
    await press(page, 'Enter');
    step('and Enter does nothing', await dialogOpen(page, 'dialog.vf-palette'));
    await press(page, 'Escape');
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

    // ------------------------------------------------------------ attribute mode
    await clearFocus(page);
    await press(page, 'Space');
    const fitted = await editor(page);
    await press(page, 'a');
    step('A enters attribute mode on the first object', await page.locator('.vf-attr-mode').isVisible()
        && /car #1.*1 of 3/.test((await page.locator('.vf-attr-mode__head').textContent()).replace(/\s+/g, ' ')),
        await page.locator('.vf-attr-mode').textContent().catch(() => 'no bar'));
    await page.waitForTimeout(300);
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
    await page.waitForFunction(async () => (await import('/static/js/globals.js')).currentImageIndex === 1);
    step('the mode goes on with the next image', await eventually(async () =>
        /1 of 3/.test(await page.locator('.vf-attr-mode__head').textContent())));
    await press(page, 'ArrowLeft');
    await page.waitForFunction(async () => (await import('/static/js/globals.js')).currentImageIndex === 0);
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
    await page.waitForTimeout(250);
    await snap(page, 'history');
    list = await entries();
    step('the first one undoes everything', list.at(-1).now && list.slice(0, -1).every((e) => e.undone));
    await press(page, 'Control+y');
    await page.waitForTimeout(250);
    step('Ctrl+Y does one again', (await entries()).at(-2).now);
    await page.locator('.ma-step').first().focus();
    await press(page, 'Enter');
    step('and the last entry all of them', await eventually(async () => (await entries())[0].now) && (await count()) === full);
    // Slowly, with the mouse, while the selected object's glow redraws the canvas.
    const entry = await page.locator('.ma-step').nth(2).boundingBox();
    await page.mouse.move(entry.x + 20, entry.y + entry.height / 2);
    await page.mouse.down();
    await page.waitForTimeout(400);
    await page.mouse.up();
    step('a slow click lands too', await eventually(async () => (await entries())[2].now));
    await page.locator('.ma-step').first().focus();
    await press(page, 'Enter');
    await eventually(async () => (await entries())[0].now);
    await press(page, 'Control+z', 'Control+d');
    await page.waitForTimeout(300);
    list = await entries();
    step('a new edit takes the place of what was undone', list[0].now && !list.some((e) => e.undone), JSON.stringify(list.slice(0, 3)));
    await clearFocus(page);
    await press(page, 'Control+s');
    step('a save is listed as it lands', await eventually(async () => /Approved/.test(await page.locator('.ma-saves').textContent())));

    // ------------------------------------------------------ shortcuts of one's own
    const settings = await owner.context().newPage();
    watch(settings, 'pwuser settings');
    await settings.goto(`${BASE}/settings/shortcuts`, { waitUntil: 'networkidle' });
    await snap(settings, 'shortcuts-settings');
    await axe(settings, 'the shortcuts page', '.vf-settings');
    const row = (id) => settings.locator(`[data-shortcut="${id}"]`);
    const changeKey = async (id, ...keys) => {
        await row(id).locator('.vf-shortcut__change').focus();
        await press(settings, 'Enter', ...keys, 'Enter');
    };
    await changeKey('tool.rect', 'w');
    step('an action takes another key', await eventually(async () =>
        (await row('tool.rect').locator('.vf-shortcut__keys').textContent()) === 'W'));
    step('the focus comes back to its row', await settings.evaluate(() =>
        document.activeElement?.closest('[data-shortcut]')?.dataset.shortcut === 'tool.rect'));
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
    await eventually(async () => !(await dialogOpen(settings, 'dialog.vf-record')));
    step('a key a class has is allowed, with a warning where the class wins',
        /picks .*kite/.test(await row('tool.rect').textContent()), await row('tool.rect').textContent());
    await snap(settings, 'shortcut-warning');
    await press(page, 's');
    await clearFocus(page);
    await page.evaluate(async () => (await import('/static/js/globals.js')).setSelectedAnnotation(null));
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

    // ---------------------------------------------------------------- the video editor
    for (const [project, keys] of [['VideoTracks', true], ['FieldsVideo', false]]) {
        await openVideo(page, project);
        const missing = await page.evaluate(async () => (await import('/static/js/actions.js')).unhandledActions());
        step(`${project}: every action of the list does something`, missing.length === 0, missing.join(', '));
        if (keys) await videoSession(page, project);
        else await segmentFromThePalette(page);
    }
} catch (error) {
    step('the session ran to its end', false, error.stack);
} finally {
    await call(owner, 'PUT', '/me/shortcuts', { shortcuts: {} }).catch(() => null);
}

/** An action that lasts while its key is held has no key to let go of in the palette: Enter ends it. */
async function segmentFromThePalette(page) {
    const segments = () => page.evaluate(async () =>
        (await import('/static/js/timelineItems.js')).timelineStore().segments.map((s) => [s.frame, s.end_frame]));
    const before = (await segments()).length;
    await press(page, 'Control+k');
    await page.keyboard.type('mark a segment');
    await press(page, 'Enter');
    step('the palette starts a segment, and says how it ends',
        await eventually(() => page.locator('.vf-note', { hasText: 'Press Enter when you are done' }).isVisible()));
    await press(page, 'ArrowRight', 'ArrowRight', 'ArrowRight');
    await page.waitForTimeout(300);
    await press(page, 'Enter');
    const made = await eventually(segments, (all) => all.length === before + 1);
    step('Enter ends it where the video is', made.length === before + 1, JSON.stringify(made));
    await press(page, 'Delete');
    await eventually(() => dialogOpen(page, '.vf-dialog'));
    await tabTo(page, '.vf-dialog button:not(.vf-btn--ghost)[class*="danger"]');
    await press(page, 'Enter');
    step('Delete takes it away, once confirmed', (await eventually(segments, (all) => all.length === before)).length === before);
    await page.waitForTimeout(1200);
}

async function videoSession(page, project) {
    const state = () => page.evaluate(async () => {
        const { globals } = await import('/static/js/video_globals.js');
        return {
            frame: globals.currentFrameIndex, mode: globals.mode, zoom: globals.viewport.zoom, objects: globals.annotations.length,
            cls: globals.selectedClass, selected: globals.selectedAnnotation?.attributes ?? null, paused: globals.currentVideo.paused,
            track: globals.selectedAnnotation ? globals.tracks.find((t) => t.id === globals.selectedAnnotation.track_id)?.attributes ?? {} : null,
        };
    });
    const schema = await call(page, 'GET', `/projects/${project}/schema`);
    const wasSchema = structuredClone(schema);
    schema.tasks[0].classes[0].attributes = [
        { key: 'parked', type: 'bool', scope: 'track', hotkey: '1' },
        { key: 'occluded', type: 'bool', scope: 'frame', hotkey: '2' },
    ];
    schema.tasks[0].classes[0].hotkey = 'c';
    delete schema.version;
    const saved = await call(page, 'PUT', `/projects/${project}/schema`, { document: schema, confirm: true, strategy: 'archive' });
    const stored = await call(page, 'GET', `/projects/${project}/schema`);
    step('a video project has a class key too', stored.tasks[0].classes[0].hotkey === 'c', JSON.stringify(saved).slice(0, 200));
    const videoId = (await call(page, 'GET', `/projects/${project}/videos`))[0].id;
    await call(page, 'DELETE', `/projects/${project}/annotations?video_id=${videoId}`);
    await openVideo(page, project);
    const label = stored.tasks[0].classes[0].name;
    step('it is beside the class', (await shownKey(page, label)) === 'C');
    const picked = [(await state()).cls];
    for (let i = 0; i < 2; i++) {
        await press(page, 'c');
        picked.push((await state()).cls);
    }
    step('and picks it, or lets go of it', picked[1] !== picked[0] && picked[2] === picked[0] && picked.includes(label), picked.join());
    for (let i = 0; i < 2; i++) {
        await press(page, 'Control+k');
        await page.keyboard.type(label);
        await press(page, 'Enter');
        await page.waitForTimeout(150);
    }
    step('picked twice in the palette it stays in hand', (await state()).cls === label);
    await page.locator('#export-btn').focus();
    await press(page, 'Enter');
    await clearFocus(page);
    const under = (await state()).mode;
    await press(page, under === 'select' ? 'r' : 's');
    step('no key acts under an open dialog', (await state()).mode === under);
    await page.locator('#export-cancel').focus();
    await press(page, 'Enter');
    // Two boxes, drawn: a drawing needs the pointer.
    const at = await page.locator('#video-canvas').boundingBox();
    for (const [dx, dy] of [[-120, -80], [60, 40]]) {
        await page.keyboard.press('r');
        await page.mouse.move(at.x + at.width / 2 + dx, at.y + at.height / 2 + dy);
        await page.mouse.down();
        await page.mouse.move(at.x + at.width / 2 + dx + 70, at.y + at.height / 2 + dy + 60, { steps: 4 });
        await page.mouse.up();
    }
    await page.mouse.move(at.x + 5, at.y + 5);
    const drawn = (await state()).objects;
    step('two boxes are drawn', drawn === 2, String(drawn));
    await press(page, 'Control+z');
    step('Ctrl+Z undoes', (await state()).objects === 1);
    await press(page, 'Control+y');
    step('Ctrl+Y does it again', (await state()).objects === 2);
    await press(page, 'Control+s');
    await page.waitForFunction(async () => (await import('/static/js/video_globals.js')).globals.dirty.size === 0);
    await press(page, 'Control+k');
    await page.keyboard.type('next frame');
    await snap(page, 'video-palette');
    await press(page, 'Enter');
    step('the palette drives the video', await eventually(async () => (await state()).frame === 1));
    await press(page, 'ArrowLeft');
    await eventually(async () => (await state()).frame === 0);
    const whole = (await state()).zoom;
    await press(page, 'a');
    step('A enters attribute mode in the video', await page.locator('.vf-attr-mode').isVisible());
    step('zoomed on the first object', (await state()).zoom > whole);
    await press(page, 'Digit1');
    step('a digit sets an attribute of the track', await eventually(async () => (await state()).track?.parked === true),
        JSON.stringify(await state()));
    await press(page, 'Digit2');
    step('or of the frame', await eventually(async () => (await state()).selected?.occluded === true), JSON.stringify(await state()));
    await eventually(async () => /Occluded.*Yes/.test(await page.locator('.vf-attr-mode__row').textContent()));
    await snap(page, 'video-attribute-mode');
    await page.locator('#video-object-panel input[type="checkbox"]').first().click();
    step('the bar follows the form', await eventually(async () => /Parked\s*No/.test(await page.locator('.vf-attr-mode__row').textContent())),
        await page.locator('.vf-attr-mode__row').textContent());
    await axe(page, 'attribute mode in the video', '.vf-attr-mode');
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.waitForTimeout(300);
    const small = (await state()).zoom;
    const rail = await page.evaluate(() => document.querySelector('.canvas-controls').getBoundingClientRect().bottom
        <= document.querySelector('.vv-stage').getBoundingClientRect().bottom);
    step('a smaller window stays on the object, its tools inside the canvas', small > whole && rail, `${small} ${rail}`);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForTimeout(300);
    await press(page, 'Tab');
    step('Tab goes to the next', /2 of 2/.test(await page.locator('.vf-attr-mode__head').textContent()));
    await press(page, 'Escape');
    step('Esc leaves, and the frame is whole again', await page.locator('.vf-attr-mode').count() === 0
        && Math.abs((await state()).zoom - whole) < 1e-6);
    await press(page, '?');
    step('the card lists the video editor’s keys', /Previous \/ next frame/.test(await page.locator('#shortcuts-card').textContent()));
    await snap(page, 'video-shortcuts-card');
    await press(page, 'Escape', 'Shift+G');
    step('the guide opens there too', await eventually(() => dialogOpen(page, 'dialog.vf-guide')));
    await press(page, 'Escape');
    // Leave the project as it was seeded.
    await call(page, 'DELETE', `/projects/${project}/annotations?video_id=${videoId}`);
    delete wasSchema.version;
    await call(page, 'PUT', `/projects/${project}/schema`, { document: wasSchema, confirm: true, strategy: 'archive' });
}

await finish();
