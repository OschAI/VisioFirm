/**
 * Work in the image editor that is not lost: edits that save themselves as
 * drafts, points of a shape taken back or deleted, a dropped shape that comes
 * back, handles under any tool, and a picture moved without an edit.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `mate`.
 */
import { BOXES, choose, expected, fresh, isSaved, leavingAsks, mate, owner as page, project, same, stored, tab, videoProject, video, write, clickAt } from './edges-lib.mjs';
import { call, chip, chipSays, clearFocus, editor, finish, openEditor, openVideo, press, problems, step } from './keyboard-lib.mjs';
import { onPage } from './shapes-lib.mjs';
import { eventually, hold, settled } from './waits.mjs';

const SAVES = '**/api/v1/**/annotations';
const state = () => page.evaluate(async () => {
    const { editor: g } = await import('/dev/js/editor.js');
    return {
        points: g.annotations.map((a) => a.keypoints?.filter(([, , v]) => v > 0).length ?? a.points?.length ?? 0),
        boxes: g.annotations.map((a) => [a.x, a.y, a.width, a.height].map(Math.round)),
        drawn: g.draft?.points?.length || (g.draft?.keypoints?.filter(([, , v]) => v > 0).length ?? 0),
        selected: g.annotations.indexOf(g.selected), point: g.point, view: [g.viewport.x, g.viewport.y, g.viewport.zoom].map(Math.round),
    };
});
const click = async (x, y, options = {}) => {
    await page.mouse.move(...await onPage(page, x, y));
    if (options.key) await page.keyboard.down(options.key);
    await page.mouse.down();
    await page.mouse.up();
    if (options.key) await page.keyboard.up(options.key);
};
async function drag([x, y], [right, bottom], key = '') {
    const [from, to] = [await onPage(page, x, y), await onPage(page, right, bottom)];
    await page.mouse.move(...from);
    if (key) await page.keyboard.down(key);
    await page.mouse.down();
    await page.mouse.move(...to, { steps: 4 });
    await page.mouse.up();
    if (key) await page.keyboard.up(key);
}
/** The same numbers, but for the pixel that a press is rounded to. */
const near = (found, wanted) => (Array.isArray(wanted)
    ? found.length === wanted.length && wanted.every((one, i) => near(found[i], one)) : Math.abs(found - wanted) <= 1);
const is = async (what, wanted) => {
    const found = await state();
    step(what, Object.entries(wanted).every(([key, value]) => (key === 'boxes' ? near : same)(found[key], value)), JSON.stringify(found));
};
const opened = (image) => eventually(async () => (await editor(page)).image === image);

await fresh('edits save themselves', async () => {
    const before = problems.length;
    const name = await project('Itself', { setup_type: 'Bounding Box', classes: ['car', 'van', 'dog'] });
    for (const image of ['shot_1.png', 'shot_2.png']) await write(name, image, BOXES);
    await openEditor(page, name);
    let sent = 0;
    page.on('request', (request) => { if (request.method() === 'PUT' && /\/annotations$/.test(request.url())) sent += 1; });
    await choose(page, 0);
    await press(page, '3');
    step('an edit is not called saved before it is', /^1 unsaved edit/.test(await chip(page)), await chip(page));
    await choose(page, 1);
    await press(page, '3');
    await eventually(() => stored(name, 'shot_1.png'), (labels) => same(labels, ['dog', 'dog']));
    step('two edits in a row are saved without a key, as one draft', same(await stored(name, 'shot_1.png'), ['dog', 'dog']) && sent === 1, `${sent} sent`);
    step('and the chip says so', /^Draft saved/.test(await chipSays(page)), await chip(page));
    step('the picture is not approved by it', !(await call(page, 'GET', `/projects/${name}/images/shot_1.png/annotations`)).reviewed);

    await press(page, 'Control+z');
    await eventually(() => stored(name, 'shot_1.png'), (labels) => same(labels, ['dog', 'van']));
    step('undo still goes back past the draft, and is saved too', same(await stored(name, 'shot_1.png'), ['dog', 'van']));
    await press(page, 'Control+z', 'Control+y', 'Control+y');
    await eventually(() => stored(name, 'shot_1.png'), (labels) => same(labels, ['dog', 'dog']));
    const history = (await call(page, 'GET', `/projects/${name}/images/shot_1.png/history`)).saves;
    step('all of it is one line in the history', history.length === 1 && history[0].action === 'draft', JSON.stringify(history.map((save) => save.action)));

    // A drag that is held still is not cut in two.
    await settled(page);
    const at = await onPage(page, 200, 215);
    await press(page, 's');
    await page.mouse.move(...at);
    await page.mouse.down();
    await page.mouse.move(at[0] + 20, at[1], { steps: 2 });
    const was = sent;
    await settled(page);
    step('nothing is sent while a shape is held', sent === was, `${sent - was} sent`);
    await page.mouse.move(at[0] + 60, at[1], { steps: 2 });
    await page.mouse.up();
    await settled(page);
    const [{ bbox: [x] }] = (await call(page, 'GET', `/projects/${name}/images/shot_1.png/annotations`)).annotations;
    step('and where it is let go of is what is saved', Math.round(x) === (await state()).boxes[0][0] && isSaved(await chip(page)), `${x} ${await chip(page)}`);

    // On to the next picture at once.
    const saving = await hold(page, SAVES, { method: 'PUT' });
    await choose(page, 1);
    await press(page, '1', 'ArrowRight');
    await opened('shot_2.png');
    await saving.asked;
    step('the picture left before its save came through is marked in the strip',
        await eventually(() => page.locator('#image-strip .is-unsaved').count(), (count) => count === 1) === 1);
    await saving.release();
    await eventually(() => page.locator('#image-strip .is-unsaved').count(), (count) => count === 0);
    step('until it has', await page.locator('#image-strip .is-unsaved').count() === 0 && same(await stored(name, 'shot_1.png'), ['dog', 'car']));

    // Out of the page, a moment after an edit.
    await choose(page, 0);
    await press(page, '2');
    await page.locator('a.dashboard').evaluate((link) => link.click());
    await page.waitForURL(/dashboard/);
    step('leaving the page saves first, and does not ask', same(await stored(name, 'shot_2.png'), ['van', 'van']), String(await stored(name, 'shot_2.png')));
    expected(before, /beforeunload/);
});

await fresh('drafts and other people', async () => {
    const before = problems.length;
    const name = await project('Others', { setup_type: 'Bounding Box', classes: ['car', 'van', 'dog'] });
    await write(name, 'shot_1.png', BOXES);
    await openEditor(page, name);
    const image = `/projects/${name}/images/shot_1.png`;
    await call(mate, 'PUT', `${image}/annotations`, { draft: true, annotations: [BOXES[1]] });
    await choose(page, 0);
    await press(page, '3');
    const question = page.locator('.vf-note', { hasText: 'someone changed' });
    await question.waitFor();
    step('a draft does not go over what a colleague saved', same(await stored(name, 'shot_1.png'), ['van']), String(await stored(name, 'shot_1.png')));
    await choose(page, 1);
    await press(page, '3');
    await settled(page);
    step('and asks once, however much is edited after it', await question.count() === 1 && same(await stored(name, 'shot_1.png'), ['van']), String(await question.count()));
    await question.getByRole('button', { name: 'Overwrite' }).click();
    await eventually(() => stored(name, 'shot_1.png'), (labels) => same(labels, ['dog', 'dog']));
    step('"Overwrite" saves all of it', same(await stored(name, 'shot_1.png'), ['dog', 'dog']) && isSaved(await chipSays(page)), await chip(page));

    // Your own pass: a draft of it would take its submission back.
    const { id } = await call(page, 'POST', `/projects/${name}/images/shot_2.png/sets`, { start: 'blank' });
    await call(page, 'PUT', `/projects/${name}/sets/${id}/annotations`, { annotations: BOXES, submit: true });
    const passed = async () => (await call(page, 'GET', `/projects/${name}/images/shot_2.png/sets`)).sets[0];
    await press(page, 'ArrowRight');
    await opened('shot_2.png');
    await tab(page, 'Mine').click();
    await eventually(async () => (await editor(page)).labels, (labels) => labels.length === 2);
    await clearFocus(page);
    await choose(page, 0);
    await press(page, '3');
    await settled(page);
    step('a submitted pass stays submitted', (await passed()).status === 'submitted' && /^1 unsaved/.test(await chip(page)), `${(await passed()).status} ${await chip(page)}`);
    step('and leaving asks about the edit', await leavingAsks(page));
    await press(page, 'Control+s');
    await eventually(async () => (await passed()).status === 'draft');
    step('Save is what opens it again', (await passed()).status === 'draft');
    await choose(page, 1);
    await press(page, '3');
    await settled(page);
    step('and from then on it saves itself', isSaved(await chip(page)), await chip(page));
    expected(before, /412/);
});

await fresh('an approved picture', async () => {
    const before = problems.length;
    const name = await project('Approved', { setup_type: 'Bounding Box', classes: ['car', 'van', 'dog'] });
    for (const image of ['shot_1.png', 'shot_2.png']) await write(name, image, BOXES);
    await call(page, 'PUT', `/projects/${name}/images/shot_1.png/annotations`, { annotations: BOXES });
    const reviewed = async (image) => (await call(page, 'GET', `/projects/${name}/images/${image}/annotations`)).reviewed;
    await openEditor(page, name);
    if ((await editor(page)).image !== 'shot_1.png') await press(page, 'ArrowLeft');
    step('the approved picture is in view', await opened('shot_1.png') === true, (await editor(page)).image);
    await choose(page, 0);
    await press(page, '3');
    await settled(page);
    step('an edit of it does not save itself', same(await stored(name, 'shot_1.png'), ['car', 'van']) && /^1 unsaved edit/.test(await chip(page)), `${await stored(name, 'shot_1.png')} ${await chip(page)}`);
    step('and leaving asks about it', await leavingAsks(page));
    await press(page, 'ArrowRight');
    await opened('shot_2.png');
    await settled(page);
    step('nor when the next one is shown, which the strip marks', same(await stored(name, 'shot_1.png'), ['car', 'van']) && await page.locator('#image-strip .is-unsaved').count() === 1);
    await choose(page, 0);
    await press(page, '3');
    await eventually(() => stored(name, 'shot_2.png'), (labels) => same(labels, ['dog', 'van']));
    step('that one saves itself, as it is not approved', same(await stored(name, 'shot_2.png'), ['dog', 'van']));
    await press(page, 'ArrowLeft');
    await opened('shot_1.png');
    await press(page, 'Control+s');
    await eventually(() => stored(name, 'shot_1.png'), (labels) => same(labels, ['dog', 'van']));
    step('Save saves the edit', same(await stored(name, 'shot_1.png'), ['dog', 'van']) && await reviewed('shot_1.png'), await chip(page));

    // Approved in this page, a moment ago.
    await press(page, 'ArrowRight');
    await opened('shot_2.png');
    await press(page, 'Control+Shift+s');
    await eventually(() => reviewed('shot_2.png'));
    await settled(page);
    if ((await editor(page)).image !== 'shot_2.png') await press(page, 'ArrowLeft');
    step('the picture just approved is in view', await opened('shot_2.png') === true, (await editor(page)).image);
    await choose(page, 0);
    await press(page, '1');
    await settled(page);
    step('one approved here does not save itself either', same(await stored(name, 'shot_2.png'), ['dog', 'van']) && /^1 unsaved/.test(await chip(page)), `${await stored(name, 'shot_2.png')} ${await chip(page)}`);
    await press(page, 'Control+s');
    await settled(page);
    expected(before, /beforeunload/);
});

await fresh('a point taken back', async () => {
    const corners = [[300, 300], [500, 300], [500, 450]];
    const first = { label: 'car', segmentation: [100, 100, 200, 100, 200, 200, 100, 200] };
    let name = await project('Corners', { setup_type: 'Segmentation', classes: ['car', 'van'] });
    await write(name, 'shot_1.png', [first]);
    await openEditor(page, name);
    await press(page, 'p');
    for (const corner of [...corners, [700, 500]]) await click(...corner);
    await is('four corners are drawn', { points: [4], drawn: 4 });
    await press(page, 'Control+z');
    await is('undo takes the last one back, and leaves the shape before', { points: [4], drawn: 3 });
    await click(700, 500);
    await press(page, 'Backspace');
    await is('so does Backspace', { points: [4], drawn: 3 });
    await press(page, 'Escape');
    await is('Esc drops it', { points: [4], drawn: 0 });
    step('and says how it comes back', await page.locator('.vf-note', { hasText: 'The polygon is dropped' }).count() === 1);
    await press(page, 'Control+z');
    await is('undo brings it back', { points: [4], drawn: 3 });
    await press(page, 'Enter');
    await is('Enter finishes it', { points: [4, 3], drawn: 0, selected: 1 });
    await press(page, 'Control+z');
    await is('and the next undo is of the whole shape', { points: [4], drawn: 0 });

    name = await project('Lines', { setup_type: 'Multi-task', tasks: [{ key: 'polyline', name: 'polyline', type: 'polyline', classes: ['car'] }] });
    await openEditor(page, name);
    await press(page, 'l');
    for (const corner of corners) await click(...corner);
    await press(page, 'Backspace');
    await is('a polyline gives its last point back too', { drawn: 2 });
    await press(page, 'Escape', 'Control+z', 'Enter');
    await is('is dropped, brought back and finished alike', { points: [2], drawn: 0 });
    await settled(page);

    name = await project('Joints', { setup_type: 'Multi-task', tasks: [{ key: 'keypoints', name: 'keypoints', type: 'keypoints', classes: ['car'] }] });
    await openEditor(page, name);
    await press(page, 'k');
    for (const corner of corners) await click(...corner);
    await press(page, 'Control+z');
    await is('and a pose its last joint', { drawn: 2 });
    await press(page, 'Escape');
    await is('is dropped', { points: [], drawn: 0 });
    await press(page, 'Control+z');
    await click(500, 450);
    await press(page, 'Enter');
    await is('brought back, gone on with and finished', { points: [3], drawn: 0 });

    // The same in a video.
    name = await videoProject('CornersVideo', { setup_type: 'Video Segmentation', classes: ['car'] });
    await settled(page);
    await openVideo(page, name);
    await press(page, '1', 'p');
    await clickAt(page, '#video-canvas', [-100, -60], [40, -60], [40, 60], [90, 80]);
    await press(page, 'Backspace');
    const drawing = async () => (await video(page)).drawing;
    step('a video takes a corner back', await drawing() === 3, String(await drawing()));
    await press(page, 'Escape');
    step('drops the outline', await drawing() === 0 && (await video(page)).objects === 0, String(await drawing()));
    await press(page, 'Control+z', 'Control+z');
    step('brings it back, and goes on from there', await drawing() === 2, String(await drawing()));
    await press(page, 'Enter');
    step('Enter needs three corners', await drawing() === 2 && (await video(page)).objects === 0);
    await clickAt(page, '#video-canvas', [40, 60]);
    await press(page, 'Enter');
    step('and then finishes it', await drawing() === 0 && (await video(page)).objects === 1, JSON.stringify(await video(page)));
    await press(page, 'Control+s');
    await chipSays(page);
});

await fresh('a point deleted', async () => {
    const outline = { label: 'car', segmentation: [200, 200, 500, 200, 600, 350, 500, 500, 200, 500] };
    const name = await project('Deleted', { setup_type: 'Segmentation', classes: ['car', 'van'] });
    await write(name, 'shot_1.png', [outline]);
    await openEditor(page, name);
    await press(page, 's');
    await click(600, 350);
    await is('a corner is selected', { selected: 0, point: 2 });
    await press(page, 'Delete');
    await is('Delete takes the corner alone', { points: [4], selected: 0 });
    await press(page, 'Control+z');
    await is('which undo gives back', { points: [5] });
    await choose(page, 0);
    await click(600, 350, { key: 'Alt' });
    await is('Alt and a click takes it too', { points: [4] });
    await press(page, 'Delete');
    await is('Delete goes on with the one before it', { points: [3], selected: 0 });
    await press(page, 'Delete');
    await is('with three left it is the shape', { points: [] });
    await press(page, 'Control+z');
    await is('and undo has that back', { points: [3] });
    // A shape just drawn has no corner selected.
    await click(210, 210);
    await press(page, 'p');
    for (const corner of [[700, 100], [800, 100], [800, 200]]) await click(...corner);
    await press(page, 'Enter', 'Delete');
    await is('a shape just drawn goes whole', { points: [3] });
    await settled(page);
});

await fresh('handles with any tool, and an empty drag', async () => {
    let name = await project('Handles', { setup_type: 'Bounding Box', classes: ['car', 'van'] });
    await openEditor(page, name);
    await press(page, '1', 'r');
    await drag([200, 200], [400, 350]);
    await drag([400, 350], [500, 400]);
    await is('a corner of the box just drawn is dragged with the box tool', { boxes: [[200, 200, 300, 200]] });
    await drag([250, 250], [350, 330]);
    await is('inside it another is drawn', { boxes: [[200, 200, 300, 200], [250, 250, 100, 80]] });

    await press(page, 's');
    await choose(page, 0);
    await page.locator('#zoom-in-btn').click();
    for (let i = 0; i < 8; i++) await page.locator('#zoom-in-btn').click();
    await clearFocus(page);
    const { view, boxes } = await state();
    await drag([150, 150], [110, 120]);
    const moved = await state();
    step('Select on empty ground moves the picture', !same(moved.view, view) && same(moved.boxes, boxes), JSON.stringify([view, moved.view]));
    step('and leaves what is selected', moved.selected === 0, String(moved.selected));
    await press(page, 'r');
    await drag([150, 150], [170, 165], 'Space');
    const again = await state();
    step('so does Space with the box tool, which draws nothing and keeps the zoom', !same(again.view, moved.view) && again.view[2] === moved.view[2]
        && again.boxes.length === 2, JSON.stringify([moved.view, again.view, again.boxes]));
    await press(page, 'Space');
    step('Space alone shows the whole picture', (await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.viewport.zoom)) < 1.3);
    await settled(page);

    name = await project('Beside', { setup_type: 'Segmentation', classes: ['car', 'van'] });
    await write(name, 'shot_1.png', [{ label: 'car', segmentation: [200, 200, 400, 200, 400, 400] }]);
    await openEditor(page, name);
    await press(page, 'p');
    await choose(page, 0);
    await drag([400, 400], [450, 420]);
    await is('a corner is dragged with the polygon tool', { points: [3], drawn: 0 });
    await click(450, 420);
    await is('and a click there begins an outline on it', { points: [3], drawn: 1 });
    await press(page, 'Escape');
    await settled(page);
});

await finish();
