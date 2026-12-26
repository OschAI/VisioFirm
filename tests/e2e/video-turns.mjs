/**
 * Saves, changes and reads of a video that are asked for at once: they go one
 * after another, so no answer is older than what the page knows by then.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `outsider`.
 */
import { call, chip, finish, openVideo, press, problems, session, step } from './keyboard-lib.mjs';
import {
    page, org, FRAMES, answer, expected, at, box, stored, has, put, boxes, draw, goTo, save, asks, quiet, told,
    VALUES, TRACKS, slow, posed, setPose, readAgain, oldAnswer,
} from './two-videos-lib.mjs';
import { onPicture, state, videoProject } from './video-lib.mjs';
import { eventually, hold, holdAnswer, settled } from './waits.mjs';

// Its modules are those of /dev/js/, which video-lib.mjs looks into.

await session('read again while a box is saved', async () => {
    const project = await videoProject(page, 'Reread', { org });
    await openVideo(page, project.name);
    await draw(page, 20, 60);
    await save(page);
    await draw(page, 120, 60);
    // Read before the server has the box, which is then saved.
    const read = await oldAnswer();
    await press(page, 'Control+s');
    await settled(page);
    await read.release();
    step('the box stays', await boxes(page) === '120,60 20,60', await boxes(page));
    await draw(page, 120, 170);
    await save(page);
    step('and the next save keeps it', ...await has(project, 0, '120,170 120,60 20,60'));

    await draw(page, 220, 60);
    const saving = await holdAnswer(page, FRAMES, { method: 'PUT', times: 1 });
    await press(page, 'Control+s');
    await saving.asked;
    await readAgain();
    await settled(page);
    await saving.release();
    step('one being saved when it is asked stays too', await boxes(page) === '120,170 120,60 20,60 220,60' && await quiet(page), await boxes(page));
});

await session('two reads, and the tracks', async () => {
    const project = await videoProject(page, 'Order', { org });
    const doc = await call(page, 'GET', `/projects/${project.name}/schema`);
    delete doc.version;
    doc.tasks[0].classes[0].attributes = [{ key: 'colour', type: 'text', scope: 'track' }];
    await call(page, 'PUT', `/projects/${project.name}/schema`, { document: doc });
    const { id: track_id } = await call(page, 'POST', `${at(project)}/tracks`, { label: 'box' });
    await put(project, 0, box(20, 170, { track_id }));
    await openVideo(page, project.name);

    let read = await oldAnswer();
    await put(project, 0, box(20, 170, { track_id }), box(120, 60));
    await readAgain();
    // Long enough for the page to ask, should it not wait: what it puts off is asked half a second later.
    await settled(page);
    await read.release();
    step('of two reads the later one is shown', await boxes(page) === '120,60 20,170', await boxes(page));
    await draw(page, 200, 60);
    await save(page);
    step('and the next save is not asked about', (await has(project, 0, '120,60 20,170 200,60'))[0] && await quiet(page), `${await stored(project, 0)} ${await chip(page)}`);

    const colour = page.locator('#video-object-panel').getByLabel(/colour/i).first();
    const pick = async (x, y) => {
        await press(page, 'v');
        await page.mouse.click(...await onPicture(page, x, y));
        await colour.waitFor();
    };
    await pick(50, 185);
    read = await oldAnswer(TRACKS);
    await colour.fill('red');
    await colour.blur();
    await settled(page);
    await read.release();
    // Read again, the box is another object.
    await pick(50, 185);
    const values = () => page.evaluate(async () => (await import('/dev/js/video.js')).editor.trackValues);
    step('a value of a whole track stays', (await values()).colour === 'red', told(await values()));

    read = await oldAnswer(TRACKS);
    await draw(page, 20, 60);
    await press(page, 'Control+s');
    await settled(page);
    await read.release();
    await has(project, 0, '120,60 20,170 20,60 200,60');
    await settled(page);
    await press(page, 'v');
    await page.mouse.click(...await onPicture(page, 50, 75));
    await settled(page);
    step('and a box just saved has its track', await colour.count() === 1, await page.locator('#video-object-panel').innerText());
});

await session('theirs, while the video is read or changed', async () => {
    const from = problems.length;
    const project = await posed('Theirs');
    // Read while the save is under way that is refused then.
    await put(project, 0, box(20, 170), box(200, 170));
    const saving = await hold(page, FRAMES, { method: 'PUT', times: 1 });
    await draw(page, 120, 60);
    await press(page, 'Control+s');
    await saving.asked;
    const read = await holdAnswer(page, TRACKS, { method: 'GET', times: 1 });
    await readAgain();
    await settled(page);
    await saving.release();
    await asks(page);
    await answer(page, 'Take theirs');
    await read.release();
    step('what was let go of does not come back', await boxes(page) === '20,170 200,170', await boxes(page));
    await draw(page, 200, 60);
    await save(page);
    step('and the next save leaves theirs', ...await has(project, 0, '20,170 200,170 200,60'));
    await asks(page);

    // A value is on its way, and a box is drawn while theirs is awaited.
    await put(project, 0, box(20, 170));
    await draw(page, 120, 60);
    await save(page);
    await goTo(page, 1);
    const value = await slow(VALUES);
    await setPose('sits');
    await value.asked;
    await goTo(page, 0);
    await answer(page, 'Take theirs');
    await draw(page, 20, 60);
    await value.release();
    const mine = '120,60 20,170 20,60 200,170 200,60';
    step('a box drawn since stays, and is asked about', await boxes(page) === mine && await asks(page) === 1, `${await boxes(page)} ${await chip(page)}`);
    await answer(page, 'Overwrite');
    await save(page);
    step('and is stored when told so', ...await has(project, 0, mine));
    expected(from);
});

await session('what waits for the server says so', async () => {
    const from = problems.length;
    const project = await posed('Waits');
    const waits = page.locator('.vf-note', { hasText: 'Waiting for the server' });
    const saidUntil = async (held) => {
        const shown = await eventually(() => waits.count(), (count) => count === 1);
        await held.release();
        const left = await eventually(() => waits.count(), (count) => count === 0);
        return [shown === 1 && left === 0, `${shown}, then ${left}`];
    };
    const saving = async () => {
        const held = await hold(page, FRAMES, { method: 'PUT', times: 1 });
        await press(page, 'Control+s');
        await held.asked;
        return held;
    };
    await draw(page, 120, 60);
    let held = await saving();
    await page.click('#accept-btn');
    step('Accept, while a save is not answered', ...await saidUntil(held));
    await eventually(() => quiet(page));
    await draw(page, 200, 60);
    held = await saving();
    await readAgain();
    step('reading what the assistant changed', ...await saidUntil(held));
    await eventually(() => quiet(page));

    await put(project, 0, box(200, 170));
    await draw(page, 120, 170);
    await save(page);
    await asks(page);
    held = await hold(page, TRACKS, { method: 'GET', times: 1 });
    await answer(page, 'Take theirs');
    step('"Take theirs"', ...await saidUntil(held));
    step('which are here then', await boxes(page) === '200,170', await boxes(page));
    expected(from);
});

await session('a video left while it is read, and a change refused', async () => {
    const from = problems.length;
    await openVideo(page, 'VideoDemo');
    const { id } = await state(page);
    const items = page.locator('.video-item');
    // Its answer never comes.
    const read = await hold(page, `**/videos/${id}/tracks`, { method: 'GET', times: 1 });
    await readAgain();
    await read.asked;
    await items.nth(1).click();
    await settled(page);
    await items.nth(0).click();
    await settled(page);
    // Its picture is decoded after the last answer came.
    const open = await eventually(async () => await page.locator('#loading-overlay').isHidden() && (await state(page)).id === id);
    step('opened again, it does not wait for what was asked before', open, await chip(page));
    await read.release();

    // One that fails in its turn is no end of the turns.
    const project = await posed('Refused');
    await page.route(VALUES, (route) => route.fulfill({ status: 409, json: { detail: 'Not this one', code: 'conflict' } }), { times: 1 });
    await setPose('sits');
    await settled(page);
    await draw(page, 120, 60);
    await save(page);
    step('a save after a change that was refused goes through', ...await has(project, 0, '120,60 20,170'));
    problems.splice(from, problems.length, ...problems.slice(from).filter((text) => !/409|ABORTED/.test(text)));
});

await finish();
