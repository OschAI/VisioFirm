/**
 * Edits in the video editor that once were lost, doubled or landed elsewhere:
 * a shape in hand when the frame or the video changes, a press that is no
 * edit, and answers that come late.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { call, chip, chipSays, finish, login, openVideo, press, refused, session, step } from './keyboard-lib.mjs';
import { drag, onPicture, openClip, state, videoProject } from './video-lib.mjs';
import { eventually, hold, settled } from './waits.mjs';

const page = await login('pwuser');
const has = (want) => eventually(() => state(page), want);
const told = async () => JSON.stringify(await state(page));
const note = (text) => page.locator('.vf-note', { hasText: text });
const said = (text) => eventually(() => note(text).count());
const clickAt = async (x, y) => page.mouse.click(...await onPicture(page, x, y));
const write = (name, id, frame, annotations) =>
    call(page, 'PUT', `/projects/${name}/videos/${id}/frames/${frame}/annotations`, { annotations, draft: true });
const stored = async (name, id) => (await call(page, 'GET', `/projects/${name}/videos/${id}/annotations`));
/** A tracked box, as a tracker leaves it. */
const tracked = (bbox) => ({ type: 'rect', label: 'box', bbox, confidence: 0.9, origin: 'tracker:cv2' });
async function openWith(name, frames, body) {
    const project = await videoProject(page, name, body);
    for (const [frame, annotations] of Object.entries(frames)) await write(project.name, project.id, frame, annotations);
    await openVideo(page, project.name);
    return project;
}
/** Answer the reading of the annotations with these, as if a tracker had been at work. */
const withProposals = (id, byFrame) => page.route(`**/videos/${id}/annotations`, (r) => r.fulfill({ json: byFrame }));

await session('a click with the rectangle tool', async () => {
    await openClip(page, 'Click');
    await press(page, '1', 'r');
    await drag(page, [20, 20], [80, 50]);
    await page.mouse.up();
    await press(page, 'Control+z');
    await clickAt(150, 30);
    const [x, y] = await onPicture(page, 200, 20);
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 1, y + 1);
    await page.mouse.up();
    step('a click, and one that trembles, draw nothing', (await state(page)).boxes.length === 0, await told());
    await press(page, 'Control+y');
    step('and what was undone can still be done again', (await state(page)).boxes.length === 1, await told());
});

await session('a small object, seen from near', async () => {
    await openClip(page, 'Small');
    await press(page, '1', 'r');
    await page.mouse.move(...await onPicture(page, 100, 180));
    for (let i = 0; i < 12; i++) await page.mouse.wheel(0, -100);
    await settled(page);
    await drag(page, [100, 180], [102, 182]);
    await page.mouse.up();
    step('a box of two pixels is drawn', (await state(page)).boxes.join(';') === '100,180,2,2', await told());
    await drag(page, [110, 160], [112, 200]);
    await page.mouse.up();
    step('and a pole two pixels wide', (await state(page)).boxes[1] === '110,160,2,40', await told());
});

await session('a box dragged out over the tools', async () => {
    await openClip(page, 'Outside');
    await press(page, '1', 'r');
    const tools = await page.locator('.canvas-controls').boundingBox();
    await page.mouse.move(...await onPicture(page, 200, 100));
    await page.mouse.down();
    // In one go, as a quick hand does it: the canvas itself hears of no move.
    await page.mouse.move(tools.x + tools.width / 2, tools.y + tools.height / 2);
    await page.mouse.up();
    const [drawn = ''] = (await state(page)).boxes;
    step('is drawn, to the edge of the picture', drawn.startsWith('200,') && drawn.split(',')[2] === '120', await told());
});

await session('a press that moves nothing', async () => {
    const { name, id } = await videoProject(page, 'Press');
    await withProposals(id, { 0: { annotations: [], predictions: [tracked([20, 20, 60, 40])] } });
    await openVideo(page, name);
    await page.click('#select-mode');
    const [x, y] = await onPicture(page, 50, 40);
    await page.mouse.move(x, y);
    await page.mouse.down();
    // As a browser does after a press, wherever the pointer is.
    await page.evaluate(([cx, cy]) => document.getElementById('video-canvas').dispatchEvent(
        new MouseEvent('mousemove', { bubbles: true, clientX: cx, clientY: cy })), [x, y]);
    await page.mouse.up();
    const after = await state(page);
    step('a tracked box that was clicked is still a proposal, and nothing is to be saved', after.selected === 0 && after.proposed[0] && after.unsaved === 0, JSON.stringify(after));
    await drag(page, [50, 40], [70, 60]);
    await page.mouse.up();
    step('dragged, it is the person\'s', (await has(({ proposed }) => proposed[0] === false)).unsaved === 1, await told());
    await page.unrouteAll();
});

await session('a shape in hand when the frame changes', async () => {
    const { name, id } = await openWith('InHand', { 0: [{ type: 'rect', label: 'van', bbox: [20, 150, 60, 40] }] });
    await press(page, '1', 'r');
    await drag(page, [150, 20], [220, 50]);
    await press(page, 'ArrowRight');
    await page.mouse.move(...await onPicture(page, 260, 90));
    await page.mouse.up();
    await settled(page);
    step('a box half drawn is on neither frame', (await state(page)).boxes.length === 0 && (await state(page)).unsaved === 0, await told());
    step('and a note says which it was', await said('The rectangle on frame 0 of clip.mp4 was not finished'), await page.locator('.vf-tray').innerText());
    await press(page, 'ArrowLeft');
    await has(({ index }) => index === 0);
    step('nor on the first', (await state(page)).boxes.length === 1, await told());

    await settled(page);
    await page.click('#select-mode');
    await drag(page, [50, 170], [90, 170]);
    await press(page, 'ArrowRight');
    await page.mouse.move(...await onPicture(page, 200, 170));
    await page.mouse.up();
    await press(page, 'Control+s');
    const boxes = async () => Object.entries(await stored(name, id)).map(([frame, { annotations }]) => `${frame}: ${annotations.map((a) => a.bbox.map(Math.round))}`).join('; ');
    step('a box being moved stays where it was when the frame changed, and is saved there',
        await eventually(boxes, (all) => all === '0: 60,150,60,40') === '0: 60,150,60,40', await boxes());
});

await session('a shape in hand when the video changes', async () => {
    await openVideo(page, 'VideoDemo');
    await page.locator('.classes-bottom .class-tag-label').first().click();
    const before = await state(page);
    await press(page, 'r');
    await drag(page, [150, 20], [220, 50]);
    await press(page, 'Control+ArrowDown');
    await page.locator('.video-item').nth(1).evaluate((item) => item.click());
    await has(({ id }) => id !== before.id);
    await page.locator('#loading-overlay').waitFor({ state: 'hidden' });
    await page.mouse.move(...await onPicture(page, 260, 90));
    await page.mouse.up();
    await settled(page);
    step('a box half drawn is not on the next video', (await state(page)).boxes.length === 0 && (await state(page)).unsaved === 0, await told());
    step('and a note says so', await said('was not finished'));

    // The same of a drag across the timeline.
    const at = await page.locator('#timeline-canvas').boundingBox();
    await page.mouse.move(at.x + 300, at.y + 10);
    await page.mouse.down();
    await page.mouse.move(at.x + 500, at.y + 10);
    await page.locator('.video-item').nth(0).evaluate((item) => item.click());
    await has(({ id }) => id === before.id);
    await page.locator('#loading-overlay').waitFor({ state: 'hidden' });
    await page.mouse.move(at.x + 700, at.y + 10, { steps: 3 });
    await page.mouse.up();
    await settled(page);
    step('nor does a drag of the timeline go on in the next video', (await state(page)).index === 0, await told());
});

await session('a corner of a box past the opposite one', async () => {
    await openWith('Corner', { 0: [{ type: 'rect', label: 'box', bbox: [100, 100, 60, 40] }] });
    await page.click('#select-mode');
    await clickAt(130, 120);
    await drag(page, [160, 140], [120, 120], [60, 60]);
    await page.mouse.up();
    step('it spans from the corner that stayed', (await state(page)).boxes[0] === '60,60,40,40', await told());
    await drag(page, [80, 80], [200, 80], [600, 80]);
    await page.mouse.up();
    step('and moved to the edge it keeps its size', /^280,\d+,40,40$/.test((await state(page)).boxes[0]), await told());
});

await session('undo during a drag, and before a track', async () => {
    const { name, id } = await openWith('Undo', {});
    await press(page, '1', 'r');
    await drag(page, [20, 20], [80, 50]);
    await page.mouse.up();
    await page.click('#select-mode');
    await clickAt(50, 35);
    const tracks = () => call(page, 'GET', `/projects/${name}/videos/${id}/tracks`);
    await eventually(tracks, (all) => all.length === 1);
    await drag(page, [50, 35], [90, 35]);
    await press(page, 'Control+z');
    await page.mouse.move(...await onPicture(page, 200, 200));
    await page.mouse.up();
    step('undo ends a drag, and takes it back', (await state(page)).boxes[0] === '20,20,60,30', await told());
    const end = page.locator('.vf-note', { hasText: 'Nothing more to undo on this frame' });
    step('nothing is said while there is more to undo', await end.count() === 0);
    await press(page, 'ArrowRight');
    await press(page, 'Control+z', 'Control+z');
    step('at the end of a frame\'s history it is said, once, and where there is more',
        await end.count() === 1 && /another frame/.test(await end.innerText()), await end.allInnerTexts().then((all) => all.join()));
    await end.getByRole('button').first().click();
    await press(page, 'ArrowLeft');
    await press(page, 'Control+z', 'Control+y');
    await clickAt(50, 35);
    await press(page, 'Control+s');
    await eventually(() => stored(name, id), (all) => all[0]?.annotations.length === 1);
    await settled(page);
    step('a box brought back is on the track it had', (await tracks()).length === 1, JSON.stringify((await tracks()).map((t) => t.id)));
});

await session('an unfinished polygon, by its corner', async () => {
    const { name, id } = await videoProject(page, 'Polygon', { setup_type: 'Video Segmentation' });
    await openVideo(page, name);
    await press(page, '1');
    for (const [x, y] of [[60, 60], [140, 60], [140, 130]]) await clickAt(x, y);
    await drag(page, [140, 130], [160, 150]);
    await page.mouse.up();
    await settled(page);
    const tracks = await call(page, 'GET', `/projects/${name}/videos/${id}/tracks`);
    step('it is still being drawn, and has no track', (await state(page)).drawing && tracks.length === 0, `${await told()} ${tracks.length}`);
    await press(page, 'Enter');
    step('and closes with its corner where it was put', await page.evaluate(async () => {
        const { editor } = await import('/dev/js/video.js');
        return editor.annotations[0]?.points?.map((p) => [p.x, p.y].map(Math.round)).join(';');
    }) === '60,60;140,60;160,150', await told());
});

await session('an attribute answered after another frame', async () => {
    const { name, id } = await videoProject(page, 'Answer');
    const doc = await call(page, 'GET', `/projects/${name}/schema`);
    delete doc.version;
    doc.tasks[0].classes[0].attributes = [{ key: 'hidden', type: 'bool', scope: 'frame', hotkey: '1' }];
    await call(page, 'PUT', `/projects/${name}/schema`, { document: doc });
    for (const frame of [0, 1, 2]) await write(name, id, frame, [{ type: 'rect', label: 'box', bbox: [20, 20, 60, 30] }]);
    await openVideo(page, name);
    await page.click('#select-mode');
    const made = await hold(page, '**/tracks');
    await clickAt(50, 35);
    await made.asked;
    const asked = page.waitForRequest((r) => /attributes/.test(r.url()) && r.method() === 'PATCH');
    await press(page, 'Alt+1', 'ArrowRight', 'ArrowRight');
    await has(({ index }) => index === 2);
    await made.release();
    const body = (await asked).postDataJSON();
    step('it is set from the frame it was asked on', body.from_frame === 0, JSON.stringify(body));
});

await session('what the save chip says, where the header is narrow', async () => {
    const size = page.viewportSize();
    await page.setViewportSize({ width: 900, height: 800 });
    await openClip(page, 'Narrow');
    const top = () => page.locator('#video-canvas').evaluate((canvas) => canvas.getBoundingClientRect().top);
    const tops = [await top()];
    await press(page, 'r', '1');
    await drag(page, [20, 170], [80, 210]);
    await page.mouse.up();
    await eventually(() => chip(page), (text) => /unsaved/.test(text));
    tops.push(await top());
    await press(page, 'Control+s');
    await chipSays(page);
    tops.push(await top());
    // A save lands during a drag too: the picture would move under the pointer.
    step('does not move the picture', new Set(tops).size === 1, tops.join());
    await page.setViewportSize(size);
});

await session('an event changed after a save', async () => {
    const [{ id }] = await call(page, 'GET', '/projects/FieldsVideo/videos');
    const response = `/projects/FieldsVideo/items/${id}/response?set=0`;
    await call(page, 'PUT', `${response}&draft=true`, { values: {}, events: [], segments: [] });
    await openVideo(page, 'FieldsVideo');
    await page.locator('#video-fields-panel:not([hidden])').waitFor();
    await press(page, 'ArrowRight', 'ArrowRight', 'm');
    await page.locator('#timeline-item-panel:not([hidden])').waitFor();
    const events = async () => (await call(page, 'GET', response)).events.map((event) => event.frame).join();
    step('the event is saved by itself', await eventually(events, (all) => all === '2') === '2', await events());
    await settled(page);
    const frame = page.locator('#timeline-item-panel input[aria-label="Frame"]');
    await frame.fill('7');
    await frame.press('Enter');
    step('and so is what is changed in its panel afterwards', await eventually(events, (all) => all === '7') === '7', await events());
    const shown = () => page.evaluate(async () => (await import('/dev/js/video.js')).editor.events.map((event) => event.frame).join());
    step('as the timeline shows', await shown() === '7', await shown());

    // Another one is marked before it while the question is open.
    await page.locator('#timeline-item-panel .vf-btn--danger').click();
    await page.locator('.vf-dialog:modal').waitFor();
    await page.evaluate(async () => {
        const { editor } = await import('/dev/js/video.js');
        editor.events.unshift({ ...editor.events[0], id: -1, frame: 1 });
    });
    await page.locator('.vf-dialog button[class*="danger"]').click();
    step('Delete takes the one asked about', await eventually(shown, (all) => all === '1') === '1', await shown());
    await eventually(events, (all) => all === '1');
    await call(page, 'PUT', `${response}&draft=true`, { values: {}, events: [], segments: [] });
});

await session('Track when the server does not answer', async () => {
    await openClip(page, 'Track');
    refused.add('GET /api/v1/tracking');
    const path = '**/api/v1/tracking';
    await page.route(path, (r) => r.fulfill({ status: 400, json: { detail: 'Not now', code: 'bad_request' } }));
    await press(page, 't');
    const dialog = page.locator('#tracker-modal.is-open');
    const retry = dialog.getByRole('button', { name: 'Retry' });
    await retry.waitFor();
    step('the dialog says that it cannot', /Could not load the ways to track/.test(await dialog.innerText()), await dialog.innerText());
    step('and offers none to start', await page.locator('#start-tracking').isDisabled() && await dialog.locator('.method-option:visible').count() === 0);
    await page.unroute(path);
    const asked = await hold(page, path, {
        before: async (route) => (await route.fetch()).json(),
        answer: (route, options) => route.fulfill({ json: {
            ...options, gpu: 'mps', cuda_available: false,
            opencv_trackers: ['mil'], opencv_missing: ['csrt', 'kcf'], opencv_hint: 'pip install the-right-one',
        } }),
    });
    await retry.click();
    await asked.asked;
    step('trying again says that they load', /Loading the ways to track/.test(await dialog.innerText()), await dialog.innerText());
    await asked.release();
    step('and brings them', await eventually(() => dialog.locator('.method-option:visible').count()) > 0 && !/Loading/.test(await dialog.innerText()));
    const gpu = await page.evaluate(() => {
        const option = document.getElementById('sam-gpu');
        return [option.textContent, option.value, option.disabled].join();
    });
    step("the GPU on offer is the server's, Apple's here", gpu === 'GPU,mps,false', gpu);
    const missing = await page.evaluate(() => {
        const note = document.getElementById('tracker-missing');
        return [document.getElementById('tracker-type').value, note.hidden, note.textContent].join(' | ');
    });
    step('trackers that are missing are named, with what brings them back', missing.startsWith('mil | false | Not installed on this server: CSRT, KCF.')
        && missing.endsWith('pip install the-right-one'), missing);
});

await finish();
