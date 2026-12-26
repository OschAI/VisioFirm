/**
 * The keys and tools of the editors in a small window: tabs, rings, labels and
 * tooltips are whole, or say that there is more.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `mate`.
 */
import { BOXES, choose, clickAt, cut, drag, fresh, mate, owner, project, same, shoot, tab, task, videoProject, write } from './edges-lib.mjs';
import { BASE, call, chipSays, finish, openEditor, openVideo, press, step } from './keyboard-lib.mjs';
import { eventually, settled, visit } from './waits.mjs';

// Its modules are those of /dev/js/, which edges-lib.mjs looks into.

/** No attribute's name is broken inside a word. */
async function wordsWhole(page, host, at) {
    const broken = await page.evaluate((selector) => [...document.querySelectorAll(`${selector} .ma-attr__name`)].filter((name) => {
        const range = document.createRange();
        range.selectNodeContents(name);
        return range.getClientRects().length > name.textContent.trim().split(/\s+/).length;
    }).map((name) => name.textContent), host);
    step(`the names in ${host} keep their words whole (${at})`, broken.length === 0, broken.join('; '));
}

/** Checkboxes whose middle is off the middle of their label's line. */
const centred = (page, host) => page.evaluate((selector) => [...document.querySelectorAll(`${selector} input[type="checkbox"]`)].map((box) => {
    const label = document.querySelector(`label[for="${box.id}"]`) ?? box.closest('.ma-attr, .ma-field')?.querySelector('label, .ma-attr__label');
    const range = document.createRange();
    const text = [...label.childNodes].find((n) => n.textContent.trim());
    range.selectNodeContents(text);
    const line = range.getBoundingClientRect();
    const b = box.getBoundingClientRect();
    return { name: label.textContent, off: Math.round(((b.top + b.bottom) / 2 - (line.top + line.bottom) / 2) * 10) / 10 };
}).filter(({ off }) => Math.abs(off) > 1.5).map(({ name, off }) => `${name}: ${off}px`), host);

const ringInfo = (page, selector) => page.evaluate((wanted) => {
    const element = document.querySelector(wanted);
    if (!element) return null;
    const style = getComputedStyle(element);
    const r = element.getBoundingClientRect();
    const shadow = /0px 0px 0px ([\d.]+)px/g;
    let spread = style.outlineStyle === 'none' ? 0 : parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset);
    for (const [, size] of style.boxShadow.matchAll(shadow)) spread = Math.max(spread, parseFloat(size));
    let room = Infinity;
    for (let box = element.parentElement; box; box = box.parentElement) {
        const s = getComputedStyle(box);
        if (s.overflowX === 'visible' && s.overflowY === 'visible') continue;
        const b = box.getBoundingClientRect();
        room = Math.min(room, r.left - b.left, r.top - b.top, b.right - r.right, b.bottom - r.bottom);
    }
    return { spread, room };
}, selector);

async function ringWhole(page, selector) {
    const info = await ringInfo(page, selector);
    return info !== null && info.room >= info.spread;
}

/** Whether a scrolling part shows that there is more of it. */
const scrollShown = (page, selector) => page.evaluate((wanted) => {
    const element = document.querySelector(wanted);
    return element.scrollHeight > element.clientHeight + 1 && element.matches('.is-more-up, .is-more-down');
}, selector);

/** A note is whole in the window and covers none of `others`, in windows of four sizes. */
async function noteKeepsClear(page, what, others) {
    const seen = [];
    for (const [width, height] of [[1500, 900], [1024, 768], [760, 800], [390, 760]]) {
        await page.setViewportSize({ width, height });
        await settled(page);
        seen.push(await page.evaluate((selectors) => {
            const tray = document.querySelector('.vf-tray').getBoundingClientRect();
            const whole = tray.left >= 0 && tray.top >= 0 && tray.right <= innerWidth && tray.bottom <= innerHeight && tray.width > 200 && tray.height > 40;
            const covered = selectors.filter((selector) => [...document.querySelectorAll(selector)].some((element) => {
                const r = element.getBoundingClientRect();
                return r.width && r.left < tray.right && r.right > tray.left && r.top < tray.bottom && r.bottom > tray.top;
            }));
            const at = [tray.left, tray.top, tray.right, tray.bottom].map(Math.round);
            return whole && !covered.length ? '' : `${innerWidth}x${innerHeight}: ${at} ${covered}`;
        }, others));
        await shoot(page, `note-${what.replaceAll(' ', '-')}-${width}`);
    }
    step(`a note keeps clear of the bars and the panel, ${what}`, seen.every((one) => !one), seen.filter(Boolean).join('; '));
}

/** Every dialog of the page, open under a new account's offer and a long error: each of its buttons can be clicked, and the notes be read. */
async function dialogsKeepClear(page, what) {
    await page.evaluate(async () => {
        const { notify } = await import('/dev/js/ui/tray.js');
        notify({ tone: 'info', title: 'New here?', body: 'A short tour shows you around.', actions: [{ label: 'Take the tour', run: () => {} }, { label: 'Not now', run: () => {} }] });
        notify({ tone: 'error', title: 'Import failed', body: 'The disk of the server is full. '.repeat(4), refs: { requestId: '9be02c11' }, actions: [{ label: 'Retry', run: () => {} }] });
    });
    const dialogs = await page.locator('.modal').evaluateAll((all) => all.map(({ id }) => id));
    const wrong = [];
    for (const [width, height] of [[1440, 900], [390, 760]]) {
        await page.setViewportSize({ width, height });
        for (const id of dialogs) {
            await page.evaluate((name) => document.getElementById(name).classList.add('is-open'), id);
            await settled(page);
            const bad = await page.evaluate((name) => {
                const reached = (element) => {
                    element.scrollIntoView({ block: 'center' });
                    const r = element.getBoundingClientRect();
                    const [x0, y0] = [(r.left + r.right) / 2, (r.top + r.bottom) / 2];
                    return [[x0, y0], [r.left + 3, y0], [r.right - 3, y0], [x0, r.top + 3], [x0, r.bottom - 3]]
                        .every(([x, y]) => element.contains(document.elementFromPoint(x, y)));
                };
                const shown = [...document.querySelectorAll(`#${name} button, .vf-tray button, .vf-note__title`)].filter((one) => one.checkVisibility());
                return shown.filter((one) => !reached(one)).map((one) => one.ariaLabel || one.textContent.trim().split('\n')[0]);
            }, id);
            if (bad.length) wrong.push(`${id} at ${width}: ${bad.join(', ')}`);
            await shoot(page, `dialog-${id}-${width}`);
            await page.evaluate((name) => document.getElementById(name).classList.remove('is-open'), id);
        }
    }
    step(`no note lies over a button of ${dialogs.length} dialogs, ${what}`, dialogs.length > 0 && !wrong.length, wrong.join('; '));
    await page.setViewportSize({ width: 1440, height: 900 });
}
const showNote = (page) => page.evaluate(async () => {
    const { notify } = await import('/dev/js/ui/tray.js');
    notify({ tone: 'ok', title: 'Added 12 suggestions', stays: true, actions: [{ label: 'Undo', run: () => {} }] });
});

await fresh('a small window', async () => {
    const page = owner;
    const name = await project('Small', { setup_type: 'Multi-task', tasks: [task('box', ['car', 'van', 'truck', 'bus', 'bicycle'], 'Objects'),
                                                                           task('classification', ['sunny', 'rainy'], 'Weather')] });
    const document = await call(page, 'GET', `/projects/${name}/schema`);
    delete document.version;
    document.tasks[0].classes[0].attributes = [{ key: 'occluded', type: 'bool', hotkey: '1' }, { key: 'colour', type: 'select', options: ['red', 'blue'], hotkey: '2' }];
    document.tasks[0].classes[0].hotkey = 'shift+2';
    await call(page, 'PUT', `/projects/${name}/schema`, { document });
    await write(name, 'shot_1.png', BOXES);
    for (const who of [mate, owner]) {
        const set = await call(who, 'POST', `/projects/${name}/images/shot_1.png/sets`, { start: 'blank' });
        await call(who, 'PUT', `/projects/${name}/sets/${set.id}/annotations`, { annotations: BOXES, submit: true });
    }
    await openEditor(mate, name);
    for (const [width, height] of [[1280, 720], [1440, 900]]) {
        const at = `${width}x${height}`;
        await page.setViewportSize({ width, height });
        await openEditor(page, name);
        const tabs = await page.evaluate(() => {
            const strip = document.getElementById('annotation-tabs');
            const r = strip.getBoundingClientRect();
            const shown = [...strip.querySelectorAll('.ma-tab')].map((t) => t.getBoundingClientRect());
            return { whole: shown.every((t) => t.left >= r.left - 1 && t.right <= r.right + 1), marked: strip.matches('.is-more-left, .is-more-right'),
                     sizes: shown.map((t) => Math.round(t.width)), strip: Math.round(r.width) };
        });
        step(`the annotation tabs are whole, or say there are more (${at})`, tabs.whole || tabs.marked, JSON.stringify(tabs));
        const keys = [];
        for (const name_ of ['Final', 'Compare', 'Mine', 'Mate']) {
            await tab(page, name_).first().click();
            await settled(page);
            const seen = await page.evaluate((text) => {
                const strip = document.getElementById('annotation-tabs').getBoundingClientRect();
                const active = document.querySelector('#annotation-tabs .ma-tab.is-active');
                const r = active?.getBoundingClientRect();
                return active?.textContent.includes(text) && r.left >= strip.left - 1 && r.right <= strip.right + 1;
            }, name_);
            if (!seen) keys.push(name_);
        }
        step(`the tab in view is whole (${at})`, keys.length === 0, keys.join());
        const header = await cut(page, '.image-info > *, #annotation-tabs .ma-tab.is-active');
        step(`the header is whole (${at})`, header.length === 0, JSON.stringify(header));
        await tab(page, 'Final').click();
        await settled(page);
        await shoot(page, `tabs-${width}`);
        await choose(page, 0);
        await settled(page);
        const off = await centred(page, '#pane-object');
        step(`a checkbox is level with its label (${at})`, off.length === 0, off.join('; '));
        await wordsWhole(page, '#pane-object', at);
        await choose(page, null);
        await press(page, '1');
        step(`the ring of the class in hand is whole (${at})`, await ringWhole(page, '#class-tags-container .class-tag.selected'),
            JSON.stringify(await ringInfo(page, '#class-tags-container .class-tag.selected')));
        const rail = await cut(page, '.canvas-controls .control-btn');
        step(`every tool is whole (${at})`, rail.length === 0 || await scrollShown(page, '.canvas-controls'), JSON.stringify(rail));
        await shoot(page, `class-in-hand-${width}`);
    }
    await page.setViewportSize({ width: 1280, height: 720 });
    const caps = await page.evaluate(() => [...document.querySelectorAll('kbd')].filter((k) => k.offsetParent !== null && /.\+./.test(k.textContent)).map((k) => k.textContent));
    await press(page, 'Shift+H');
    await settled(page);
    const more = await page.evaluate(() => [...document.querySelectorAll('kbd')].filter((k) => /.[+ ]./.test(k.textContent.replace(/^Page .*$/, ''))).map((k) => k.textContent));
    await press(page, 'a');
    await settled(page);
    const mode = await page.evaluate(() => [...document.querySelectorAll('.vf-attr-mode kbd')].filter((k) => /.[+ ]./.test(k.textContent)).map((k) => k.textContent));
    step('a combination is one cap for each key, everywhere', caps.length + more.length + mode.length === 0, [...new Set([...caps, ...more, ...mode])].join(', '));
    await press(page, 'Escape');

    // The tooltip follows its control, or goes.
    await page.locator('#undo-btn').hover();
    await page.waitForSelector('.vf-tip:popover-open');
    const tipCaps = await page.evaluate(() => [...document.querySelectorAll('.vf-tip kbd')].map((k) => k.textContent));
    step('the tooltip draws its key the same way', same(tipCaps, [process.platform === 'darwin' ? 'Cmd' : 'Ctrl', 'Z']), tipCaps.join());
    // One shown by the focus, which no mouse takes away.
    await page.mouse.move(2, 2);
    await page.keyboard.press('Tab');
    await page.locator('#undo-btn').focus();
    await page.waitForSelector('.vf-tip:popover-open');
    await page.setViewportSize({ width: 1440, height: 900 });
    await settled(page);
    const beside = await page.evaluate(() => {
        const tip = document.querySelector('.vf-tip:popover-open')?.getBoundingClientRect();
        if (!tip) return true;
        const r = document.getElementById('undo-btn').getBoundingClientRect();
        return Math.abs((tip.top + tip.bottom) / 2 - (r.top + r.bottom) / 2) < 20 && r.left - tip.right < 20 && r.left >= tip.right;
    });
    step('a tooltip does not stay behind when the window is resized', beside);
    await page.mouse.move(5, 5);

    // The label map's strip of tools.
    const mask = await project('SmallMask', { setup_type: 'Semantic Segmentation', classes: ['road', 'sky', 'tree'] });
    for (const [width, height] of [[1280, 720], [1440, 900]]) {
        await page.setViewportSize({ width, height });
        await openEditor(page, mask);
        const parts = await cut(page, '#mask-bar > *, .canvas-controls .control-btn');
        step(`the label map’s tools are whole (${width}x${height})`, parts.length === 0, JSON.stringify(parts).slice(0, 500));
        const [submit, beside] = await page.evaluate(() => ['#approve-btn', '.wf-actions'].map((of) => {
            const r = document.querySelector(of).getBoundingClientRect();
            return (r.top + r.bottom) / 2;
        }));
        step(`Submit stays beside Skip and Next (${width}x${height})`, Math.abs(submit - beside) < 2, `${submit} ${beside}`);
        await shoot(page, `label-map-${width}`);
    }

    // The video editor.
    const clip = await videoProject('SmallVideo', { setup_type: 'Video Detection', classes: ['box', 'van'] });
    const doc = await call(page, 'GET', `/projects/${clip}/schema`);
    delete doc.version;
    doc.tasks[0].classes[0].attributes = [{ key: 'parked', type: 'bool', scope: 'track', hotkey: '1' }, { key: 'occluded', type: 'bool', scope: 'frame', hotkey: '2' },
                                          { key: 'partly_out_of_frame', type: 'bool', scope: 'frame', hotkey: '3' }];
    await call(page, 'PUT', `/projects/${clip}/schema`, { document: doc });
    for (const [width, height] of [[1280, 720], [1440, 900]]) {
        const at = `${width}x${height}`;
        await page.setViewportSize({ width, height });
        await openVideo(page, clip);
        await press(page, '1', 'r');
        await drag(page, '#video-canvas', [-120, -80], [-50, -20]);
        await clickAt(page, '#video-canvas', [-85, -50]);
        await page.waitForSelector('#video-object-panel .ma-attr');
        await settled(page);
        step(`the ring of the label in hand is whole in the video (${at})`, await ringWhole(page, '.classes-bottom :is(.selected, .highlighted)'),
            JSON.stringify(await ringInfo(page, '.classes-bottom :is(.selected, .highlighted)')));
        const off = await centred(page, '#video-object-panel');
        step(`the video’s checkboxes are level with their labels (${at})`, off.length === 0, off.join('; '));
        const lines = await page.evaluate(() => [...document.querySelectorAll('#video-object-panel .ma-attr')].filter((row) => {
            const key = row.querySelector('.vf-keys, kbd')?.getBoundingClientRect();
            const name = document.createRange();
            name.selectNodeContents([...row.querySelector('.ma-attr__label').childNodes].find((node) => node.textContent.trim()));
            const text = name.getBoundingClientRect();
            return key && (key.top > text.bottom - 2 || key.bottom < text.top + 2);
        }).map((row) => row.textContent));
        step(`a label and its key share a line (${at})`, lines.length === 0, lines.join('; '));
        await wordsWhole(page, '#video-object-panel', at);
        const rail = await cut(page, '.canvas-controls .control-btn');
        step(`every tool of the video is whole (${at})`, rail.length === 0 || await scrollShown(page, '.canvas-controls'), JSON.stringify(rail));
        await shoot(page, `video-small-${width}`);
        await press(page, 'Control+z', 'Control+s');
        await chipSays(page);
    }

    // More classes than the list shows: the one picked is in view, and stays there when the list gets shorter.
    const many = await videoProject('ManyLabels', { setup_type: 'Video Detection',
                                                                    classes: Array.from({ length: 60 }, (_, i) => `label ${i + 1}`) });
    await page.setViewportSize({ width: 1440, height: 900 });
    await openVideo(page, many);
    await press(page, 'Control+k');
    await page.keyboard.type('label 45');
    await press(page, 'Enter');
    step('a class picked by name is scrolled into view in the video', await eventually(() => ringWhole(page, '.classes-bottom .selected')),
        JSON.stringify(await ringInfo(page, '.classes-bottom .selected')));
    await page.setViewportSize({ width: 1280, height: 720 });
    await settled(page);
    step('and stays in view in a smaller window', await eventually(() => ringWhole(page, '.classes-bottom .selected')),
        JSON.stringify(await ringInfo(page, '.classes-bottom .selected')));
});

await fresh('a note in a small window', async () => {
    const page = owner;
    const around = ['.labeling-area > :not(.image-workspace)', '.canvas-controls', '.ma-panel'];
    const [name, clip] = [await project('Notes', { setup_type: 'Bounding Box', classes: ['car', 'van'] }),
                          await videoProject('NotesVideo', { setup_type: 'Video Detection', classes: ['box', 'van'] })];
    for (const [kind, folder] of [['image', name], ['scene', 'Room3D']]) {
        await page.setViewportSize({ width: 1500, height: 900 });
        await openEditor(page, folder);
        await showNote(page);
        await noteKeepsClear(page, `${kind} editor`, around);
        await page.locator('#side-panel-fold').click();
        await noteKeepsClear(page, `${kind} editor with its panel folded`, around);
        await page.locator('#side-panel-fold').click();
    }
    await page.setViewportSize({ width: 1500, height: 900 });
    await openVideo(page, clip);
    await showNote(page);
    await noteKeepsClear(page, 'video editor', ['.vv-main > :not(.vv-stage)', '.canvas-controls']);
    await page.setViewportSize({ width: 1440, height: 900 });
});

await fresh('a note while a dialog is open', async () => {
    const page = owner;
    const [name, clip] = [await project('Dialogs', { setup_type: 'Bounding Box', classes: ['car', 'van'] }),
                          await videoProject('DialogsVideo', { setup_type: 'Video Detection', classes: ['box', 'van'] })];
    await page.setViewportSize({ width: 1440, height: 900 });
    await visit(page, `${BASE}/dashboard/`);
    await dialogsKeepClear(page, 'dashboard');
    await openEditor(page, name);
    await dialogsKeepClear(page, 'image editor');
    await openVideo(page, clip);
    await dialogsKeepClear(page, 'video editor');
});

await finish();
