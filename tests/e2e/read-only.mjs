/**
 * Someone else's annotations and the comparison are looked at: whatever is
 * pressed, clicked or called there, nothing is written and nothing changes.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `mate`.
 */
import { BOXES, SHAPES, choose, clickAt, drag, expected, fresh, mate, owner, project, tab, task, write } from './edges-lib.mjs';
import { axe, call, clearFocus, editor, finish, openEditor, press, problems, snap, step } from './keyboard-lib.mjs';
import { eventually, settled } from './waits.mjs';

await fresh('read-only tabs', async () => {
    const name = await project('Passes', { setup_type: 'Multi-task', tasks: [task('box', ['car', 'van'])] });
    const document = await call(owner, 'GET', `/projects/${name}/schema`);
    delete document.version;
    document.tasks[0].classes[0].attributes = [{ key: 'occluded', type: 'bool', hotkey: '1' }, { key: 'plate', type: 'text' }];
    await call(owner, 'PUT', `/projects/${name}/schema`, { document });
    await write(name, 'shot_1.png', BOXES);
    const set = await call(mate, 'POST', `/projects/${name}/images/shot_1.png/sets`, { start: 'blank' });
    await call(mate, 'PUT', `/projects/${name}/sets/${set.id}/annotations`, { annotations: BOXES, submit: true });
    const page = owner;
    await openEditor(page, name);
    await choose(page, 0);
    await press(page, 'a');
    step('attribute mode is on in Final', await page.locator('.vf-attr-mode').isVisible());
    await page.locator('#annotation-tabs .ma-tab', { hasText: 'Mate' }).click();
    await eventually(() => page.locator('#annotation-view.is-readonly').count());
    await settled(page);
    step('it leaves in someone else’s annotation', await page.locator('.vf-attr-mode').count() === 0);
    await clearFocus(page);
    await choose(page, 0);
    await press(page, 'a');
    step('and does not start there', await page.locator('.vf-attr-mode').count() === 0);
    const values = () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.map((a) => a.attributes?.occluded ?? null));
    await press(page, 'Alt+1', '1');
    const box = page.locator('#pane-object input[type="checkbox"]');
    step('its attributes are shown, not changed', await box.count() === 1 && await box.isDisabled() && (await values()).every((v) => v !== true),
        `${await box.count()} ${JSON.stringify(await values())}`);
    await snap(page, 'readonly-attributes');
    await axe(page, 'a read-only object’s attributes', '#pane-object');
    await page.evaluate(async () => {
        const { editor: g } = await import('/dev/js/editor.js');
        g.setAttribute(g.annotations[0], 'occluded', true);
    });
    step('nothing can set one, whoever asks', (await values()).every((v) => v !== true), JSON.stringify(await values()));
    await tab(page, 'Final').click();
});

/** The one-click tool, which answers without its model here. */
const SEGMENT = /\/segment(\/prepare)?$/;

/** Every way the page has to change an annotation, tried on what is in view, whatever it says is allowed. */
async function tryEveryEdit(page) {
    const select = (index) => choose(page, index);
    // The class bar, its search, the palette.
    await page.evaluate(() => document.querySelectorAll('#class-tags-container .class-tag-label').forEach((button) => button.click()));
    for (const cls of ['car', 'van']) {
        await select(0);
        await clearFocus(page);
        await press(page, '/');
        await page.keyboard.type(cls);
        await press(page, 'Enter');
        await clearFocus(page);
        await press(page, 'Control+k');
        await page.keyboard.type(cls);
        await press(page, 'Enter', 'Escape');
        await clearFocus(page);
    }
    // Every key, with an object selected; those that leave the image or the page are not edits.
    const held = ['', 'Shift+', 'Alt+', 'Control+'];
    const keys = [...'123456789abcdefghijklmnopqrstuvwxyz[],.;', 'Delete', 'Backspace', 'Enter', 'ArrowUp', 'ArrowDown'];
    const leave = new Set(['Control+w', 'Control+t', 'Control+n', 'Control+r', 'Control+l', 'Control+p', 'Control+o', 'Control+j', 'Control+h', 'Control+u', 'Alt+d', 'Alt+f', 'Alt+e']);
    // In one go: on a slow machine the page answers each call after a key late, as it draws first.
    const again = () => page.evaluate(async () => {
        const { editor: g } = await import('/dev/js/editor.js');
        document.querySelectorAll('dialog:modal').forEach((dialog) => dialog.close());
        document.activeElement?.blur?.();
        g.select(g.annotations[0]);
    });
    await again();
    for (const modifier of held) {
        for (const key of keys) {
            if (leave.has(modifier + key)) continue;
            await page.keyboard.press(modifier + key);
            await again();
        }
    }
    // The canvas, with every tool in hand.
    for (const tool of ['select', 'rect', 'polygon', 'polyline', 'point', 'keypoints', 'order', 'magic']) {
        await page.evaluate(async (mode) => {
            const { editor: g } = await import('/dev/js/editor.js');
            g.takeTool(mode);
            g.pickClass('car');
            g.select(null);
        }, tool);
        await drag(page, '#labeling-canvas', [-120, -60], [40, 40]);
        await clickAt(page, '#labeling-canvas', [-60, -40], [20, -40], [20, 30]);
        await press(page, 'Enter');
        await select(0);
        await drag(page, '#labeling-canvas', [0, 0], [30, 30]);
    }
    // The panels, the tool rail and the buttons below, pressed and filled in though they may be disabled.
    await page.evaluate(() => {
        const inside = '#pane-object, #pane-text, #pane-fields, #tag-bar, #view3d-panel, #box3d-rotate-bar, #mask-bar, .control-panel';
        for (const part of document.querySelectorAll(inside)) {
            for (const control of part.querySelectorAll('button, input, select, textarea')) {
                // Skipping or rejecting an image and going to the next are decisions, not edits.
                if (control.closest('.vf-save, .wf-actions')) continue;
                control.disabled = false;
                control.readOnly = false;
                if (control.tagName === 'BUTTON') control.click();
                else {
                    if (control.type === 'checkbox') control.checked = !control.checked;
                    else if (control.type !== 'file') control.value = control.type === 'number' ? '3' : 'changed';
                    control.dispatchEvent(new Event('input', { bubbles: true }));
                    control.dispatchEvent(new Event('change', { bubbles: true }));
                }
            }
        }
        for (const id of ['approve-btn', 'undo-btn', 'redo-btn', 'delete-btn', 'duplicate-btn', 'box3d-delete']) document.getElementById(id)?.click();
        document.querySelectorAll('dialog:modal').forEach((dialog) => dialog.close());
    });
    // And what they all end in, called directly.
    return page.evaluate(async () => {
        const { editor } = await import('/dev/js/editor.js');
        const [first] = editor.annotations;
        editor.select(first ?? null);
        editor.duplicateSelected();
        editor.undo();
        if (first) {
            editor.setAttribute(first, 'occluded', true);
            editor.orderAnnotation(first);
            editor.reorderLine(first, 1);
        }
        editor.nudgeBox3D('up', false);
        editor.markBox3DEdited();
        editor.saveBox3DEdits();
        await editor.placeBox3D({ cx: 0, cy: 0, cz: 5, length: 1, width: 1, height: 1, yaw: 0, pitch: 0, roll: 0 }, 'car', editor.editKey);
        await editor.segmentArea({ x: 200, y: 200 });
        await editor.saveDraft();
        return editor.pushToUndoStack();
    });
}

/** Someone else's pass and the comparison are looked at: no way to edit sends anything, or changes what is shown. */
async function nothingWritten(kind) {
    const page = owner;
    // The editor draws its whole canvas on every frame. Without a GPU a larger window
    // takes longer than a frame, and every key and call then waits for several.
    const size = page.viewportSize();
    await page.setViewportSize({ width: 1280, height: 720 });
    const known = problems.length;
    const outline = { x: 150, y: 150, width: 80, height: 60, score: 0.9, backend: 'test', polygon: [[150, 150], [230, 150], [230, 210]], box3d: null, mask: null };
    await page.route(SEGMENT, (route) => route.fulfill({ json: outline }));
    const shape = SHAPES[kind];
    const name = await project(`Look${kind.replace(/\W/g, '').slice(0, 12)}`, /[A-Z]/.test(kind)
        ? { setup_type: kind, classes: ['car', 'van'] } : { setup_type: 'Multi-task', tasks: [task(kind, ['car', 'van'])] });
    if (kind === 'Bounding Box') {
        const document = await call(page, 'GET', `/projects/${name}/schema`);
        delete document.version;
        document.fields = [{ key: 'weather', type: 'text' }, { key: 'checked', type: 'bool', hotkey: '9' }];
        for (const cls of document.tasks[0].classes) cls.attributes = [{ key: 'occluded', type: 'bool', hotkey: '1' }];
        const answer = await call(page, 'PUT', `/projects/${name}/schema`, { document });
        if (answer.detail) throw new Error(JSON.stringify(answer));
    }
    const set = await call(mate, 'POST', `/projects/${name}/images/shot_1.png/sets`, { start: 'blank' });
    await write(name, 'shot_1.png', [shape]);
    const answer = await call(mate, 'PUT', `/projects/${name}/sets/${set.id}/annotations`, { annotations: [{ ...shape, label: 'van' }], submit: true });
    if (answer.detail) throw new Error(`${kind}: ${JSON.stringify(answer)}`);
    const everything = async () => JSON.stringify([
        await call(page, 'GET', `/projects/${name}/images/shot_1.png/annotations`),
        await call(page, 'GET', `/projects/${name}/sets/${set.id}/annotations`),
        (await call(page, 'GET', `/projects/${name}/images/shot_1.png/history`)).saves.map((save) => save.id)]);
    const before = await everything();
    for (const view of ['Mate', 'Compare']) {
        await openEditor(page, name);
        await tab(page, view).click();
        await eventually(() => tab(page, view).getAttribute('aria-selected'), (v) => v === 'true');
        await settled(page);
        await clearFocus(page);
        const shown = () => page.evaluate(async () => JSON.stringify((await import('/dev/js/editor.js')).editor.annotations
            .map((a) => ({ ...a, attributes: Object.keys(a.attributes ?? {}).length ? a.attributes : undefined }))));
        const was = await shown();
        const writes = [];
        const watch = (request) => {
            if (request.method() !== 'GET' && /\/(annotations|sets|predictions|response)\b(?!:validate)/.test(request.url())) {
                writes.push(`${request.method()} ${new URL(request.url()).pathname}`);
            }
        };
        page.on('request', watch);
        const may = await tryEveryEdit(page);
        const is = await shown();
        const at = (await editor(page)).image;
        await clearFocus(page);
        await press(page, 'ArrowRight');
        await settled(page);
        page.off('request', watch);
        const after = await everything();
        step(`${kind}, ${view}: no edit is sent, or shown`, !may && at === 'shot_1.png' && writes.length === 0 && is === was && after === before,
            [at, may, ...new Set(writes), ...(is === was ? [] : [was, is]), ...(after === before ? [] : [before, after])].join(' ').slice(0, 1500));
    }
    await page.unroute(SEGMENT);
    await page.setViewportSize(size);
    expected(known, /beforeunload/);
}

// Label maps and 3D scenes keep one annotation per image: they have no such tabs.
for (const kind of Object.keys(SHAPES)) await fresh(`nothing written, ${kind}`, () => nothingWritten(kind));

await finish();
