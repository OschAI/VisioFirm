/**
 * The video editor saves by itself what is edited: each frame once, in drafts,
 * and not what only the person can decide on.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `outsider`.
 */
import { call, chip, chipSays, finish, openVideo, press, problems, session, step } from './keyboard-lib.mjs';
import { page, org, told, at, box, stored, has, put, boxes, draw, goTo, question, answer, expected } from './two-videos-lib.mjs';
import { deleteSelected, state, videoProject } from './video-lib.mjs';
import { eventually, settled } from './waits.mjs';

// Its modules are those of /dev/js/, which video-lib.mjs looks into.

await call(page, 'PATCH', '/me/preferences', { autosave: true });

/** The frames sent, one by one, since the last look. */
let sent = [];
page.on('request', (request) => {
    const [, frame] = /frames\/(\d+)\/annotations/.exec(request.url()) ?? [];
    if (request.method() === 'PUT' && frame) sent.push(Number(frame));
});
const isSaved = async () => /^(Draft saved|Saved)/.test(await chip(page));
const tracks = async (project, frame) =>
    ((await call(page, 'GET', `${at(project)}/annotations`))[frame]?.annotations ?? []).map(({ track_id }) => track_id);
const dirty = (count) => new RegExp(`^${count} unsaved edit`);

await session('a video saves itself', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Itself', { org });
    await openVideo(page, project.name);
    sent = [];
    for (const frame of [0, 1, 2]) {
        await goTo(page, frame);
        await draw(page, 20 + frame, 170);
    }
    step('edits are saved without a key', (await has(project, 2, '22,170'))[0] && (await has(project, 0, '20,170'))[0] && (await has(project, 1, '21,170'))[0], await stored(project, 2));
    await settled(page);
    step('each frame once, as a draft', told([...sent].sort()) === '[0,1,2]' && /^Draft saved/.test(await chipSays(page)), `${sent} ${await chip(page)}`);
    const [track] = await tracks(project, 0);

    await press(page, 'Control+z');
    step('undo goes back past it, on the frame in view alone', (await has(project, 2, ''))[0] && await stored(project, 1) === '21,170', `${await stored(project, 2)} / ${await stored(project, 1)}`);
    await goTo(page, 0);
    await press(page, 'Control+z');
    step('and on another frame', ...await has(project, 0, ''));
    await press(page, 'Control+y');
    step('redo puts the box back', ...await has(project, 0, '20,170'));
    step('on the track it had', told(await tracks(project, 0)) === told([track]), told([await tracks(project, 0), track]));

    // Left a moment after the edit.
    await draw(page, 200, 170);
    await page.locator('a.dashboard').evaluate((link) => link.click());
    await page.waitForURL(/dashboard/);
    step('leaving the page saves first, and does not ask', await stored(project, 0) === '20,170 200,170', await stored(project, 0));
    await openVideo(page, project.name);
    step('and all of it is there again', await boxes(page) === '20,170 200,170', await boxes(page));
    expected(from);
});

await session('an approved frame, and one of somebody else', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Finished', { org });
    await call(page, 'PUT', `${at(project)}/frames/0/annotations`, { annotations: [{ label: 'box', bbox: [20, 170, 60, 30] }] });
    await openVideo(page, project.name);
    await draw(page, 200, 170);
    await settled(page);
    step('an approved frame does not save itself', await stored(project, 0) === '20,170' && dirty(1).test(await chip(page)), `${await stored(project, 0)} ${await chip(page)}`);
    await goTo(page, 1);
    await draw(page, 20, 170);
    step('another one does', ...await has(project, 1, '20,170'));
    await settled(page);
    step('and the chip still counts the first', dirty(1).test(await chip(page)) && await stored(project, 0) === '20,170', await chip(page));
    await page.locator('a.dashboard').evaluate((link) => link.click());
    const asks = page.locator('.vf-dialog:modal', { hasText: 'Leave with unsaved edits?' });
    await asks.waitFor();
    await asks.getByRole('button', { name: 'Stay' }).click();
    step('leaving asks about it', await stored(project, 0) === '20,170');
    await press(page, 'Control+s');
    step('Save saves it', (await has(project, 0, '20,170 200,170'))[0] && /saved/i.test(await chipSays(page)), await chip(page));

    await put(project, 2, box(10, 10));
    await goTo(page, 2);
    await draw(page, 100, 170);
    await question(page).waitFor();
    step('somebody else\'s frame is asked about', await stored(project, 2) === '10,10', await stored(project, 2));
    sent = [];
    await draw(page, 200, 170);
    await goTo(page, 3);
    await draw(page, 20, 170);
    await settled(page);
    step('once, until it is answered', sent.length === 0 && await question(page).count() === 1, `${sent}`);
    await answer(page, 'Overwrite');
    step('then all is saved', (await has(project, 2, '100,170 200,170'))[0] && (await has(project, 3, '20,170'))[0] && await eventually(isSaved), `${await stored(project, 3)} ${await chip(page)}`);
    expected(from);
});

await session('many frames, refused or offline', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Flood', { org });
    await openVideo(page, project.name);
    const refusedOnes = /frames\/[0-4]\/annotations/;
    await page.route(refusedOnes, (route) => (route.request().method() === 'PUT'
        ? route.fulfill({ status: 422, json: { detail: 'Not this one', code: 'invalid_request' } }) : route.continue()));
    for (const frame of [0, 1, 2, 3, 4]) {
        await goTo(page, frame);
        await draw(page, 20, 170);
        await settled(page);
    }
    step('each refused frame was sent once', told([...sent].filter((frame) => frame < 5).sort()) === '[0,1,2,3,4]', `${sent}`);
    sent = [];
    await goTo(page, 5);
    await draw(page, 20, 170);
    step('an edit of another frame is saved', ...await has(project, 5, '20,170'));
    await settled(page);
    step('sends that alone, and the chip still says what is not saved', told(sent) === '[5]' && /^Not saved/.test(await chip(page)), `${sent} ${await chip(page)}`);
    await goTo(page, 4);
    await deleteSelected(page);
    await page.unroute(refusedOnes);
    await press(page, 'Control+s');
    step('Save sends the rest', (await has(project, 0, '20,170'))[0] && await eventually(isSaved), await chip(page));

    sent = [];
    const any = /frames\/\d+\/annotations/;
    await page.route(any, (route) => route.abort('internetdisconnected'));
    for (let frame = 6; frame < 20; frame++) {
        await goTo(page, frame);
        await draw(page, 20, 170);
    }
    await chipSays(page, /^Offline/);
    step('offline, one request is tried again, not one for each frame', new Set(sent).size === 1, `${sent}`);
    await page.unroute(any);
    sent = [];
    // The page is hidden before it hears that there is a network again.
    await page.evaluate(() => {
        Object.defineProperty(document, 'hidden', { value: true, configurable: true });
        document.dispatchEvent(new Event('visibilitychange'));
        delete document.hidden;
        window.dispatchEvent(new Event('online'));
    });
    step('back online, all are saved', (await has(project, 6, '20,170'))[0] && (await has(project, 19, '20,170'))[0] && await eventually(isSaved), await chip(page));
    await settled(page);
    step('with one request each', sent.length === new Set(sent).size && sent.length === 14, `${sent}`);
    step('and nothing is left', (await state(page)).unsaved === 0);
    expected(from, /422|DISCONNECTED/);
});

await finish();
