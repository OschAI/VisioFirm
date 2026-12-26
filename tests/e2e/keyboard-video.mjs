/**
 * The keyboard in the video editor, with the keyboard alone but for drawing:
 * a class's key, the command palette, attribute mode, undo, the shortcuts card
 * and the guide. The image editor's is keyboard.mjs.
 *
 * Expects `tests/e2e/serve.py` running with its video projects VideoTracks and
 * FieldsVideo.
 */
import { axe, call, clearFocus, dialogOpen, finish, login, openVideo, press, session, shownKey, snap, step, tabTo } from './keyboard-lib.mjs';
import { eventually, settled } from './waits.mjs';

const page = await login('pwuser');
await call(page, 'PUT', '/me/shortcuts', { shortcuts: {} });

/** A project's editor, in which every action of the list has something to do. */
async function open(project) {
    await openVideo(page, project);
    const missing = await page.evaluate(async () => (await import('/dev/js/ui/keyboard/actions.js')).unhandledActions());
    step(`${project}: every action of the list does something`, missing.length === 0, missing.join(', '));
}

await session('classes, the palette and attributes', async () => {
    const project = 'VideoTracks';
    await open(project);
    const state = () => page.evaluate(async () => {
        const { editor } = await import('/dev/js/video.js');
        return {
            frame: editor.index, mode: editor.tool, zoom: editor.viewport.zoom, objects: editor.annotations.length,
            cls: editor.className, selected: editor.selected?.attributes ?? null, paused: editor.video.paused,
            track: editor.trackValues,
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
    step('and picks it: in hand already, it stays there', picked.every((name) => name === label), picked.join());
    for (let i = 0; i < 2; i++) {
        await press(page, 'Control+k');
        await page.keyboard.type(label);
        await press(page, 'Enter');
        await settled(page);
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
    await eventually(() => page.evaluate(async () => (await import('/dev/js/video.js')).editor.unsaved === 0));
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
    await settled(page);
    const small = (await state()).zoom;
    const rail = await page.evaluate(() => document.querySelector('.canvas-controls').getBoundingClientRect().bottom
        <= document.querySelector('.vv-stage').getBoundingClientRect().bottom);
    step('a smaller window stays on the object, its tools inside the canvas', small > whole && rail, `${small} ${rail}`);
    await page.setViewportSize({ width: 1440, height: 900 });
    await settled(page);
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
});

/** An action that lasts while its key is held has no key to let go of in the palette: Enter ends it. */
await session('a segment, by the palette', async () => {
    await open('FieldsVideo');
    const segments = () => page.evaluate(async () =>
        (await import('/dev/js/video.js')).editor.segments.map((s) => [s.frame, s.end_frame]));
    const before = (await segments()).length;
    await press(page, 'Control+k');
    await page.keyboard.type('mark a segment');
    await press(page, 'Enter');
    step('the palette starts a segment, and says how it ends',
        await eventually(() => page.locator('.vf-note', { hasText: 'Press Enter when you are done' }).isVisible()));
    await press(page, 'ArrowRight', 'ArrowRight', 'ArrowRight');
    await settled(page);
    await press(page, 'Enter');
    const made = await eventually(segments, (all) => all.length === before + 1);
    step('Enter ends it where the video is', made.length === before + 1, JSON.stringify(made));
    await press(page, 'Delete');
    await eventually(() => dialogOpen(page, '.vf-dialog'));
    await tabTo(page, '.vf-dialog button:not(.vf-btn--ghost)[class*="danger"]');
    await press(page, 'Enter');
    step('Delete takes it away, once confirmed', (await eventually(segments, (all) => all.length === before)).length === before);
    await settled(page);
});

await finish();
