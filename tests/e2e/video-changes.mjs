/**
 * What a page has the server do to stored boxes, beside saving frames: a value
 * set on a track, proposals accepted, a range deleted. A save meanwhile, or
 * after an answer that was lost, asks nobody about it and undoes nothing of it;
 * and what a colleague did in that time is still asked about.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `outsider`.
 */
import { call, chip, finish, openVideo, press, problems, session, step } from './keyboard-lib.mjs';
import {
    page, org, FRAMES, question, answer, expected, at, box, stored, has, put, boxes, draw, goTo, save, asks, online, lost, quiet,
    VALUES, ACCEPT, DELETE, LISTED, slow, posed, setPose, readAgain,
} from './two-videos-lib.mjs';
import { deleteInRange, deleteSelected, onPicture, state, videoProject } from './video-lib.mjs';
import { eventually, hold, settled } from './waits.mjs';

// Its modules are those of /dev/js/, which video-lib.mjs looks into.

const onServer = async (project, frame) => (await call(page, 'GET', `${at(project)}/annotations`))[frame];
/** "20,170 sits": each box a person has on a frame, with its value; those proposed in brackets. */
const said = async (project, frame) => {
    const { annotations = [], predictions = [] } = await onServer(project, frame) ?? {};
    const text = ({ bbox, attributes }) => [bbox.slice(0, 2).map(Math.round).join(), attributes?.pose].filter(Boolean).join(' ');
    return [...annotations.map(text), ...predictions.map((each) => `(${text(each)})`)].sort().join('; ');
};
const becomes = async (project, frame, wanted) => {
    const now = await eventually(() => said(project, frame), (all) => all === wanted);
    const calm = await eventually(() => quiet(page));
    return [now === wanted && calm, `${now} | ${await chip(page)}`];
};

await session('a value, and a save meanwhile', async () => {
    const project = await posed('Value');
    const answered = await slow(VALUES);
    await setPose('sits');
    await answered.asked;
    await draw(page, 120, 170);
    await press(page, 'Control+s');
    await settled(page);
    await answered.release();
    step('a box saved before the answer: both stay, and nothing is asked', ...await becomes(project, 0, '120,170; 20,170 sits'));
    await page.locator('#video-canvas').focus().catch(() => null);
    await press(page, 'Control+z');
    await save(page);
    step('and an undo of the box leaves the value', ...await becomes(project, 0, '20,170 sits'));

    const from = problems.length;
    await page.route(VALUES, lost, { times: 1 });
    await setPose('stands');
    await settled(page);
    await draw(page, 200, 170);
    await save(page);
    step('its answer lost: the same', ...await becomes(project, 0, '20,170 stands; 200,170'));
    step('and the page shows it', (await page.evaluate(async () => (await import('/dev/js/video.js')).editor.annotations.map(({ attributes }) => attributes?.pose ?? '-').sort().join())) === '-,stands');

    // Read before a value was set, and answered after it: that is not what the server has.
    const read = await slow(LISTED);
    await readAgain();
    await read.asked;
    await setPose('kneels');
    await settled(page);
    await read.release();
    await draw(page, 120, 60);
    await save(page);
    step('a value set while the video is read again stays', ...await becomes(project, 0, '120,60; 20,170 kneels; 200,170'));

    // The colleague's is asked about all the same.
    await page.route(VALUES, lost, { times: 1 });
    await setPose('lies');
    await draw(page, 200, 60);
    await eventually(async () => (await onServer(project, 0)).annotations.some(({ attributes }) => attributes?.pose === 'lies'));
    await put(project, 0, box(10, 10));
    await save(page);
    step('but a colleague\'s box since is asked about', await asks(page) === 1 && await stored(project, 0) === '10,10', await stored(project, 0));
    expected(from);
});

await session('accepted, and a save meanwhile', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Accepted', { org });
    const proposed = box(20, 170, { confidence: 0.6, origin: 'tracker:x' });
    for (const [what, frame, hear] of [['before the answer', 0, slow], ['its answer lost', 1, async (pattern) => { await page.route(pattern, lost, { times: 1 }); }]]) {
        await put(project, frame, proposed);
        await openVideo(page, project.name);
        await goTo(page, frame);
        const answered = await hear(ACCEPT);
        await page.click('#accept-btn');
        await eventually(async () => (await onServer(project, frame)).annotations.length === 1);
        await draw(page, 120, 170);
        await press(page, 'Control+s');
        await settled(page);
        await answered?.release();
        step(`a box saved, ${what}: both stay, and nothing is asked`, ...await becomes(project, frame, '120,170; 20,170'));
    }
    expected(from);
});

await session('a range deleted', async () => {
    const project = await videoProject(page, 'Range', { org });
    for (const frame of [0, 1, 2]) await put(project, frame, box(20, 170));
    await openVideo(page, project.name);
    await page.click('#mark-in');
    await goTo(page, 1);
    await page.click('#mark-out');
    // Another one is there by now.
    await put(project, 0, box(20, 170), box(120, 170));
    const dialog = page.locator('.vf-dialog');
    await deleteInRange(page, '#remove-segment-annotations');
    await dialog.waitFor();
    const asked = await dialog.innerText();
    step('says how many, and shows them all', /Delete 3 annotations on frames 0–1\?/.test(asked), asked);
    await put(project, 1, box(20, 170), box(200, 170));
    const answered = await slow(DELETE);
    await dialog.getByRole('button', { name: 'Delete' }).click();
    await answered.asked;
    await goTo(page, 0);
    await draw(page, 200, 60);
    await press(page, 'Control+s');
    await settled(page);
    await answered.release();
    step('a box drawn and saved before the answer is all that is on its frame', ...await becomes(project, 0, '200,60'));
    step('one that came after the question stays', /200,170/.test(await said(project, 1)), await said(project, 1));
    step('and so does what is outside', await said(project, 2) === '20,170', await said(project, 2));

    // Drawn while the video is read, before it is asked: counted, and deleted too.
    const read = await slow(LISTED);
    await deleteInRange(page, '#remove-segment-annotations');
    await read.asked;
    await goTo(page, 1);
    await draw(page, 120, 60);
    await read.release();
    await dialog.waitFor();
    const all = await dialog.innerText();
    await dialog.getByRole('button', { name: 'Delete' }).click();
    const gone = await page.locator('.vf-note', { hasText: 'Deleted 4 annotations' }).waitFor().then(() => boxes(page), () => 'not said');
    step('one drawn while they are counted is counted and deleted', /Delete 4 annotations/.test(all) && gone === '' && await said(project, 0) === '' && await said(project, 1) === '',
        `${all} | ${gone} | ${await said(project, 0)} | ${await said(project, 1)}`);

    // A copy is an object of its own.
    await put(project, 0, box(20, 170));
    await readAgain();
    await goTo(page, 0);
    await eventually(() => boxes(page), (shown) => shown === '20,170');
    const deleting = await slow(DELETE);
    await deleteInRange(page, '#remove-segment-annotations');
    await dialog.getByRole('button', { name: 'Delete' }).click();
    await deleting.asked;
    await press(page, 'v');
    await page.mouse.click(...await onPicture(page, 50, 185));
    await page.click('#duplicate-btn');
    await press(page, 'Control+s');
    await deleting.release();
    step('a copy made of one before the answer stays', ...await becomes(project, 0, '20,170'));
    await deleteInRange(page, '#remove-segment-preannotations');
    step('with nothing to delete, that is said', await page.locator('.vf-note', { hasText: 'No suggestions on frames 0–1' }).waitFor().then(() => true, () => false));
});

await session('a deletion that was not done', async () => {
    const from = problems.length;
    const project = await posed('Not deleted');
    await page.click('#mark-in');
    await page.click('#mark-out');
    await page.route(DELETE, (route) => route.abort('internetdisconnected'), { times: 1 });
    await deleteInRange(page, '#remove-segment-annotations');
    await page.locator('.vf-dialog').getByRole('button', { name: 'Delete' }).click();
    await page.locator('.vf-note', { hasText: 'Could not delete' }).waitFor();
    await setPose('sits');
    await eventually(() => said(project, 0), (all) => all === '20,170 sits');
    await draw(page, 120, 170);
    await save(page);
    step('what was not deleted is not taken for somebody else\'s', ...await becomes(project, 0, '120,170; 20,170 sits'));
    expected(from);
});

await session('what goes by the frames, while a save waits', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Waits', { org });
    await put(project, 0, box(20, 170));
    await openVideo(page, project.name);
    await page.click('#mark-in');
    await page.click('#mark-out');
    await page.route(FRAMES, (route) => route.fulfill({ status: 500, json: { detail: 'Broken' } }));
    await draw(page, 120, 170);
    const tells = (title) => page.locator('.vf-note', { hasText: `${title}: not all frames are saved yet` }).waitFor().then(() => true, () => false);
    for (const [button, title] of [['#remove-segment-annotations', 'Nothing deleted'], ['#accept-btn', 'Nothing accepted'], ['#vf-tracker-btn', 'Tracking not started']]) {
        await (button.startsWith('#remove') ? deleteInRange(page, button) : page.click(button));
        step(`${title}: that is said`, await tells(title));
    }
    step('and nothing was deleted', await stored(project, 0) === '20,170', await stored(project, 0));
    problems.splice(from, problems.length, ...problems.slice(from).filter((text) => !/500/.test(text)));
});

await session('a mark moved, points tracked and an export, while a save waits', async () => {
    const from = problems.length;
    const tells = (title) => page.locator('.vf-note', { hasText: `${title}: not all frames are saved yet` }).waitFor().then(() => true, () => false);
    const fail = () => page.route(FRAMES, (route) => route.fulfill({ status: 500, json: { detail: 'Broken' } }));
    // Requests for what must wait: none is to be sent.
    const sent = [];
    page.on('request', (request) => {
        if (/\/(attributes|tracking|exports?)(\?|$)/.test(request.url()) && request.method() !== 'GET') sent.push(request.url());
    });
    const project = await posed('Marks');
    const { annotations: [{ track_id }] } = await onServer(project, 0);
    for (const [frame, pose] of [[0, 'sits'], [1, 'sits'], [2, 'stands'], [3, 'stands']]) await put(project, frame, box(20, 170, { track_id, attributes: { pose } }));
    await openVideo(page, project.name);
    await fail();
    await draw(page, 120, 170);
    const [edge, width] = await eventually(() => page.evaluate(async () => {
        const { editor } = await import('/dev/js/video.js');
        const { left, top } = editor.timeline.getBoundingClientRect();
        return [editor.laneBoundaries().map(({ x, y }) => [left + x, top + y])[0], (editor.timeline.clientWidth - 104) / editor.frames.length];
    }), ([found]) => found);
    await page.mouse.move(...edge);
    await page.mouse.down();
    await page.mouse.move(edge[0] - width, edge[1], { steps: 4 });
    await page.mouse.up();
    step('a value whose beginning is moved: that is said', await tells('Attribute not moved'));
    await page.click('#export-btn');
    await page.locator('.format-option:visible').first().click();
    await page.click('#export-start');
    step('an export: that is said', await tells('Nothing exported'));
    await page.unroute(FRAMES);
    await save(page);
    await eventually(() => quiet(page));

    const [{ id }] = await call(page, 'GET', '/projects/VideoPose/videos');
    const poses = { name: 'VideoPose', id };
    const pose = { type: 'keypoints', label: 'person', keypoints: [[20, 20, 2], [80, 20, 2], [80, 80, 2], [20, 80, 2]] };
    const poseOn = (...annotations) => call(page, 'PUT', `${at(poses)}/frames/3/annotations`, { annotations, draft: true });
    await poseOn(pose);
    await openVideo(page, 'VideoPose');
    await goTo(page, 3);
    await page.click('#select-mode');
    await page.mouse.click(...await onPicture(page, 20, 20));
    await fail();
    await press(page, 'Control+d');
    await page.locator('#video-object-panel').getByRole('button', { name: /Track points/ }).click();
    step('points to track: that is said', await tells('Points not tracked'));
    step('and none of them was asked of the server', sent.length === 0, sent.join());
    await page.unroute(FRAMES);
    await save(page);
    await eventually(() => quiet(page));
    await poseOn();
    problems.splice(from, problems.length, ...problems.slice(from).filter((text) => !/500/.test(text)));
});

await session('theirs, after an answer was lost', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Lost', { org });
    await put(project, 0, box(20, 170));
    await openVideo(page, project.name);
    const waits = () => eventually(() => chip(page), (text) => /retry/.test(text));

    await press(page, 'v');
    await page.mouse.click(...await onPicture(page, 50, 185));
    await page.route(FRAMES, lost, { times: 1 });
    await deleteSelected(page);
    await press(page, 'Control+s');
    await waits();
    await put(project, 0, box(20, 170));
    await online(page);
    step('a box deleted here that they put back is asked about', await asks(page) === 1 && await stored(project, 0) === '20,170', await stored(project, 0));
    await answer(page, 'Take theirs');
    await eventually(() => boxes(page), (all) => all === '20,170');

    await page.route(FRAMES, lost, { times: 1 });
    await draw(page, 120, 170);
    await press(page, 'Control+s');
    await waits();
    await put(project, 0, box(20, 170));
    await online(page);
    step('and one drawn here that they deleted', await asks(page) === 1 && await stored(project, 0) === '20,170', await stored(project, 0));
    // One edit more, not saved: theirs are taken instead of it too.
    await draw(page, 200, 60);
    await answer(page, 'Take theirs');
    step('"Take theirs" lets go of what is not saved either', await boxes(page) === '20,170' && (await state(page)).unsaved === 0, `${await boxes(page)} ${await chip(page)}`);

    // The page finds its own box, and before it goes on theirs comes.
    await page.route(FRAMES, lost, { times: 1 });
    await draw(page, 120, 60);
    await press(page, 'Control+s');
    await waits();
    await page.route(LISTED, async (route) => {
        const response = await route.fetch();
        await put(project, 0, box(10, 10));
        await route.fulfill({ response });
    }, { times: 1 });
    await draw(page, 200, 60);
    await press(page, 'Control+s');
    await asks(page);
    step('one that comes between two tries is asked about with its frame', /changed frame 0 of/.test(await question(page).innerText()) && await stored(project, 0) === '10,10', await question(page).innerText());
    await answer(page, 'Overwrite');
    step('and answered once', ...await has(project, 0, '120,60 20,170 200,60'));
    expected(from);
});

await session('asked beside a frame that is refused', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Beside', { org });
    await openVideo(page, project.name);
    await page.route('**/frames/0/annotations', (route) => route.fulfill({ status: 422, json: { detail: 'No such box here', code: 'invalid' } }));
    for (const frame of [0, 1]) {
        await goTo(page, frame);
        await draw(page, 20, 170);
    }
    await put(project, 1, box(200, 60));
    await save(page);
    step('the question comes up, not the refusal', await asks(page) === 1 && /frame 1 of/.test(await question(page).innerText()), await page.locator('.vf-tray').innerText());
    await press(page, 'v');
    await page.mouse.click(...await onPicture(page, 50, 185));
    const panel = page.locator('#video-object-panel');
    step('and the box that is asked about is not marked as refused', (await state(page)).selected === 0 && !/changed since/.test(await panel.innerText()), await panel.innerText());
    await goTo(page, 0);
    await page.mouse.click(...await onPicture(page, 50, 185));
    step('as the other one is', /No such box here/.test(await panel.innerText()), await panel.innerText());
    expected(from);
});

await session('a run that ends while a save is refused', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Run', { org });
    const { id: track_id } = await call(page, 'POST', `${at(project)}/tracks`, { label: 'box' });
    await put(project, 0, box(20, 170, { track_id }));
    await put(project, 6, box(140, 170, { track_id }));
    await openVideo(page, project.name);
    await page.click('#vf-tracker-btn');
    await page.click('.method-option[data-method="interpolate"]');
    const run = await hold(page, '**/jobs/**');
    await page.click('#start-tracking');
    await goTo(page, 2);
    await draw(page, 200, 60);
    await page.route(FRAMES, (route) => route.fulfill({ status: 422, json: { detail: 'No such box here', code: 'invalid' } }));
    await run.release();
    await page.locator('.vf-note', { hasText: 'Tracked' }).waitFor();
    step('what is not saved stays', await boxes(page) === '200,60', await boxes(page));
    await goTo(page, 3);
    step('and the other frames show the proposals', await boxes(page) === '80,170', await boxes(page));
    expected(from);
});

await finish();
