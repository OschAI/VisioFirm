/**
 * Whole tracks, from their names on the timeline: split, merged, given another
 * class, deleted, each undone and done again, and each in one request: with the
 * connection cut or the page closed in the middle it is done, or it is not;
 * and the names of many tracks.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { axe, call, finish, login, openVideo, problems, session, step } from './keyboard-lib.mjs';
import { videoProject } from './video-lib.mjs';
import { eventually, hold, holdAnswer, settled } from './waits.mjs';

const page = await login('pwuser');
const told = JSON.stringify;
const rows = page.locator('#track-names button');
const item = (text) => page.locator('.vv-track-menu [role="menuitem"]', { hasText: text });

/** A project of 20 frames, and what it takes to put a track on some of them. */
async function clip(name, body) {
    const project = await videoProject(page, name, body);
    const path = `/projects/${project.name}/videos/${project.id}`;
    const frames = Array.from({ length: 20 }, () => []);
    return {
        ...project,
        async track(label, from, to, attributes = {}) {
            const { id } = await call(page, 'POST', `${path}/tracks`, { label });
            for (let frame = from; frame <= to; frame++) {
                frames[frame].push({ type: 'rect', label, bbox: [10 + 5 * frame, 20 + (id % 7) * 20, 30, 18], track_id: id, attributes });
            }
            return id;
        },
        async write() {
            for (const [frame, annotations] of frames.entries()) {
                if (annotations.length) await call(page, 'PUT', `${path}/frames/${frame}/annotations`, { annotations, draft: false });
            }
        },
        /** By track, the class and the frames of its objects on the server. */
        async stored() {
            const byFrame = await call(page, 'GET', `${path}/annotations`);
            const found = {};
            for (const [frame, { annotations }] of Object.entries(byFrame)) {
                for (const { track_id: id, label } of annotations) (found[id] ??= { label, frames: [] }).frames.push(Number(frame));
            }
            return found;
        },
        values: async (frame) => (await call(page, 'GET', `${path}/annotations`))[frame].annotations.map(({ attributes }) => attributes),
    };
}
const frameOn = (found, frame) => Object.values(found).some(({ frames }) => frames.includes(frame));
const spans = (found) => Object.values(found).map(({ label, frames }) => `${label} ${frames[0]}-${frames.at(-1)}`).sort().join(', ');
const goTo = async (frame) => {
    await page.fill('#frame-input', String(frame));
    await page.keyboard.press('Enter');
    await settled(page);
};
async function openMenu(name) {
    await page.locator('#track-names').getByRole('button', { name }).click();
    await page.locator('.vv-track-menu').waitFor();
}

await session('split, merge and another class', async () => {
    const video = await clip('Tracks', { setup_type: 'Video Detection', classes: ['box', 'van'] });
    await call(page, 'PUT', `/projects/${video.name}/classes/box/schema`, { attributes: [{ key: 'colour', type: 'select', options: ['red', 'blue'], scope: 'frame' }] });
    await video.track('box', 0, 9, { colour: 'red' });
    await video.track('box', 12, 15);
    await video.track('van', 0, 3);
    await video.write();
    await openVideo(page, video.name);
    await rows.first().waitFor();
    const has = (want) => eventually(async () => spans(await video.stored()), (text) => text === want);

    await goTo(0);
    await openMenu('box #1');
    step('a track is not split where it begins, and that is said', await item('Split at frame 0').getAttribute('aria-disabled') === 'true'
        && /after its first one/.test(await item('Split').innerText()), await item('Split').innerText());
    await axe(page, 'the menu of a track', '.vv-track-menu');
    await page.keyboard.press('Escape');
    step('Escape goes back to its name', await rows.first().evaluate((name) => name === document.activeElement));

    await goTo(5);
    await openMenu('box #1');
    await item('Split at frame 5').click();
    let now = await has('box 0-4, box 12-15, box 5-9, van 0-3');
    step('split, the rest is a track of its own', now === 'box 0-4, box 12-15, box 5-9, van 0-3', now);
    await goTo(18);
    await page.click('#undo-btn');
    now = await has('box 0-9, box 12-15, van 0-3');
    step('undone from any frame', now === 'box 0-9, box 12-15, van 0-3', now);
    await page.click('#redo-btn');
    now = await has('box 0-4, box 12-15, box 5-9, van 0-3');
    step('and done again', now === 'box 0-4, box 12-15, box 5-9, van 0-3', now);
    await page.click('#undo-btn');
    await has('box 0-9, box 12-15, van 0-3');

    await openMenu('box #2');
    await item('Merge into').click();
    const dialog = page.locator('.vf-dialog');
    await axe(page, 'the choice of a track', '.vf-dialog');
    await dialog.getByRole('button', { name: 'Merge' }).click();
    now = await has('box 0-15, van 0-3');
    step('merged, two tracks are one', now === 'box 0-15, van 0-3', now);
    await page.click('#undo-btn');
    now = await has('box 0-9, box 12-15, van 0-3');
    step('and two again', now === 'box 0-9, box 12-15, van 0-3', now);

    await openMenu('box #1');
    await item('another class').click();
    const asked = await dialog.innerText();
    step('it says the class, and how many objects get another', /of the class “box”/.test(asked) && /all its 10 objects, one on each frame/.test(asked), asked.replace(/\s+/g, ' '));
    await dialog.getByRole('button', { name: 'Change class' }).click();
    now = await has('box 12-15, van 0-3, van 0-9');
    step('another class is of all of the track', now === 'box 12-15, van 0-3, van 0-9', now);
    await eventually(() => page.locator('#track-names button', { hasText: 'van' }).count(), (count) => count === 2);
    await page.click('#undo-btn');
    now = await has('box 0-9, box 12-15, van 0-3');
    const values = await eventually(() => video.values(3), (all) => told(all).includes('red'));
    step('undone, with the values it had', now === 'box 0-9, box 12-15, van 0-3' && told(values).includes('"colour":"red"'), `${now} ${told(values)}`);
});

await session('a split that is not stored', async () => {
    const video = await clip('Refused', { setup_type: 'Video Detection', classes: ['box'] });
    await video.track('box', 0, 9);
    await video.write();
    await openVideo(page, video.name);
    await rows.first().waitFor();
    await goTo(5);
    const saving = await hold(page, /\/tracks\/\d+\/split$/, { method: 'POST' });
    await openMenu('box #1');
    await item('Split at frame 5').click();
    await saving.asked;
    const said = page.locator('.vf-note', { hasText: 'is split' });
    step('while it is on its way, it is not said to be done', await said.count() === 0);
    await saving.release();
    step('once it is stored, it is', await eventually(() => said.count()) === 1 && spans(await video.stored()) === 'box 0-4, box 5-9', spans(await video.stored()));
});

/** What the page asked the server to change while this ran, but for its view of it. */
async function changesDuring(run) {
    const made = [];
    const note = (request) => { if (request.method() !== 'GET' && /\/(tracks|annotations|videos)\//.test(request.url())) made.push(`${request.method()} ${request.url().split('/').at(-1)}`); };
    page.on('request', note);
    await run();
    await settled(page);
    page.off('request', note);
    return made.join(', ');
}

await session('a track is deleted, and each change is one request', async () => {
    const video = await clip('Deleted', { setup_type: 'Video Detection', classes: ['box', 'van'] });
    await video.track('box', 0, 9);
    const second = await video.track('box', 12, 15);
    await video.write();
    // In the middle of the picture, where a click finds it.
    await call(page, 'PUT', `/projects/${video.name}/videos/${video.id}/frames/13/annotations`, { draft: false, annotations: [{ type: 'rect', label: 'box', bbox: [140, 100, 40, 40], track_id: second }] });
    await openVideo(page, video.name);
    await rows.first().waitFor();
    await goTo(5);
    const change = async (name, text, confirm) => changesDuring(async () => {
        await openMenu(name);
        await item(text).click();
        if (confirm) await page.locator('.vf-dialog').getByRole('button', { name: confirm }).click();
    });
    const undone = (button = '#undo-btn') => changesDuring(() => page.click(button));
    const is = async (name, made, want, stored) => {
        const now = spans(await video.stored());
        step(name, made === want && now === stored, `${made}; ${now}`);
    };
    await is('deleted', await change('box #1', 'Delete the track'), 'POST delete', 'box 12-15');
    step('and off the timeline', await rows.count() === 1);
    await is('back again', await undone(), 'PUT annotations', 'box 0-9, box 12-15');
    await is('deleted again', await undone('#redo-btn'), 'POST delete', 'box 12-15');
    await is('and back', await undone(), 'PUT annotations', 'box 0-9, box 12-15');
    // It is a new track, after the others of its class.
    await is('split', await change('box #2', 'Split at frame 5'), 'POST split', 'box 0-4, box 12-15, box 5-9');
    await is('one again', await undone(), 'POST merge', 'box 0-9, box 12-15');
    await is('merged', await change('box #2', 'Merge into', 'Merge'), 'POST merge', 'box 0-15');
    await is('two again', await undone(), 'PUT annotations', 'box 0-9, box 12-15');
    const relabelled = await change('box #2', 'another class', 'Change class');
    step('another class', /^PATCH \d+$/.test(relabelled), relabelled);
    await is('and the one it had', await undone(), 'PUT annotations', 'box 0-9, box 12-15');

    await goTo(13);
    await page.click('#select-mode');
    await page.locator('#video-canvas').click();
    await page.keyboard.press('Delete');
    await page.keyboard.press('Control+s');
    const without = await eventually(() => video.stored(), (found) => !frameOn(found, 13));
    await change('box #1', 'Merge into', 'Merge');
    await undone();
    await undone();
    await page.keyboard.press('Control+s');
    const back = await eventually(() => video.stored(), (found) => frameOn(found, 13));
    step('an edit of a frame from before a merge is undone on its own track', !frameOn(without, 13) && spans(back) === 'box 0-9, box 12-15' && Object.keys(back).length === 2, told(back));
    await page.reload();
    await rows.first().waitFor();
    step('as it is when it is read again', await rows.count() === 2);
});

await session('a change of a track, cut off', async () => {
    const video = await clip('CutOff', { setup_type: 'Video Detection', classes: ['box'] });
    const id = await video.track('box', 0, 9);
    await video.write();
    await openVideo(page, video.name);
    await rows.first().waitFor();
    await goTo(5);
    const from = problems.length;
    const notes = page.locator('.vf-note', { hasText: 'Track not split' });

    await page.route(/\/split$/, (route) => route.abort('internetdisconnected'));
    await openMenu('box #1');
    await item('Split at frame 5').click();
    await notes.first().waitFor();
    await settled(page);
    step('the request is lost: nothing is split, here and there', spans(await video.stored()) === 'box 0-9' && await rows.count() === 1);
    await page.unroute(/\/split$/);
    await notes.first().getByRole('button', { name: /close|dismiss/i }).click();

    const lost = await hold(page, /\/split$/, { before: (route) => route.fetch(), answer: (route) => route.abort('internetdisconnected') });
    await openMenu('box #1');
    await item('Split at frame 5').click();
    await lost.asked;
    await lost.release();
    await notes.first().waitFor();
    await eventually(() => rows.count(), (count) => count === 2);
    step('the answer is lost: all of it is split, and the page shows it', spans(await video.stored()) === 'box 0-4, box 5-9' && await rows.count() === 2, `${spans(await video.stored())}, ${await rows.count()} rows`);
    problems.length = from;

    await call(page, 'PUT', `/projects/${video.name}/videos/${video.id}/frames/2/annotations`, { draft: false, annotations: [{ type: 'rect', label: 'box', bbox: [1, 1, 9, 9], track_id: id }] });
    await openMenu('box #1');
    await item('Delete the track').click();
    await page.locator('.vf-note', { hasText: 'Track not deleted' }).waitFor();
    await settled(page);
    step('a colleague saved a frame of it meanwhile: nothing is deleted', spans(await video.stored()) === 'box 0-4, box 5-9' && await rows.count() === 2);
    problems.length = from;
    await openMenu('box #1');
    await item('Delete the track').click();
    await eventually(() => rows.count(), (count) => count === 1);
    step('read again, it can be', spans(await video.stored()) === 'box 5-9', spans(await video.stored()));
});

await session('the page is closed right after', async () => {
    const seen = [];
    for (const wait of ['none', 'asked', 'done']) {
        const video = await clip(`Closed${wait}`, { setup_type: 'Video Detection', classes: ['box'] });
        await video.track('box', 0, 19);
        await video.write();
        const other = await page.context().newPage();
        await openVideo(other, video.name);
        await other.locator('#track-names button').first().click();
        const held = wait === 'done' ? await holdAnswer(other, /\/delete$/) : null;
        const asked = wait === 'asked' ? other.waitForRequest(/\/delete$/) : held?.asked;
        await other.locator('.vv-track-menu [role="menuitem"]', { hasText: 'Delete the track' }).click();
        await asked;
        await other.close();
        // The next change of the video waits until that one is through.
        const free = await eventually(async () => spans(await video.stored()), (now) => now === '' || wait !== 'done');
        seen.push(free);
        const tracks = await call(page, 'GET', `/projects/${video.name}/videos/${video.id}/tracks`);
        step(`closed, ${wait}: it is deleted or it is not`, ['', 'box 0-19'].includes(free) && [0, 1].includes(tracks.length), `${free}; ${tracks.length}`);
    }
    step('and once the server did it, it is', seen.at(-1) === '', told(seen));
});

await session('more frames than can be put back at once', async () => {
    const video = await clip('Long', { setup_type: 'Video Detection', classes: ['box', 'van'] });
    await video.track('box', 0, 9);
    await video.track('box', 12, 15);
    await video.write();
    await page.route(/\/projects\/[^/]+\/videos$/, async (route) => {
        const answer = await route.fetch();
        await route.fulfill({ response: answer, json: (await answer.json()).map((each) => ({ ...each, frames_at_once: 5 })) });
    });
    await openVideo(page, video.name);
    await rows.first().waitFor();
    const has = (want) => eventually(async () => spans(await video.stored()), (text) => text === want);
    const dialog = page.locator('.vf-dialog');
    const undo = page.locator('#undo-btn');

    await goTo(2);
    await openMenu('box #1');
    await item('Split at frame 2').click();
    let now = [await has('box 0-1, box 12-15, box 2-9')];
    for (const [button, want] of [['#undo-btn', 'box 0-9, box 12-15'], ['#redo-btn', 'box 0-1, box 12-15, box 2-9'], ['#undo-btn', 'box 0-9, box 12-15']]) {
        await page.click(button);
        now.push(await has(want));
    }
    step('a split of many frames is undone, done again and undone', now.join(' | ') === 'box 0-1, box 12-15, box 2-9 | box 0-9, box 12-15 | box 0-1, box 12-15, box 2-9 | box 0-9, box 12-15', now.join(' | '));

    await openMenu('box #1');
    await item('Delete the track').click();
    await dialog.waitFor();
    const said = await dialog.innerText();
    step('before a deletion it is said that there is no undo', /no undo/.test(said) && /10 frames, and at most 5/.test(said), said);
    await axe(page, 'the question', '.vf-dialog');
    await dialog.getByRole('button', { name: 'Cancel' }).click();
    await settled(page);
    step('not wanted, nothing is deleted', spans(await video.stored()) === 'box 0-9, box 12-15');

    await openMenu('box #1');
    await item('another class').click();
    await dialog.getByRole('button', { name: 'Change class' }).click();
    await dialog.getByText('with no undo').waitFor();
    await dialog.getByRole('button', { name: 'Change class' }).click();
    now = await has('box 12-15, van 0-9');
    await page.locator('.vf-note', { hasText: 'It cannot be undone' }).first().waitFor();
    const asked = await changesDuring(() => undo.click());
    step('wanted, it is done, and undo asks for nothing', now === 'box 12-15, van 0-9' && asked === '', `${now} ${asked}`);

    await openMenu('box #1');
    await item('Delete the track').click();
    await has('van 0-9');
    await undo.click();
    now = await has('box 12-15, van 0-9');
    step('a short track is put back as ever', now === 'box 12-15, van 0-9', now);
    await page.unroute(/\/projects\/[^/]+\/videos$/);
});

await session('fifty tracks', async () => {
    await page.setViewportSize({ width: 1024, height: 700 });
    const video = await clip('Fifty', { setup_type: 'Video Detection', classes: ['box', 'articulated lorry'] });
    for (let i = 0; i < 50; i++) await video.track(i % 10 ? 'box' : 'articulated lorry', i % 5, 10 + i % 7);
    await video.write();
    await openVideo(page, video.name);
    await eventually(() => rows.count(), (count) => count === 50);
    const boxOf = (selector) => page.locator(selector).boundingBox();
    const [stage, timeline] = [await boxOf('.vv-stage'), await boxOf('.timeline-frames')];
    step('the picture keeps the most of the window', stage.height > timeline.height, `${stage.height} ${timeline.height}`);
    const tall = await rows.evaluateAll((all) => all.map((name) => name.getBoundingClientRect().height));
    step('every row is as tall as one of a few', tall.every((height) => height === 18), told(tall));
    step('and has the whole name in its tooltip', (await rows.first().getAttribute('data-tip')).startsWith('articulated lorry #1'));
    await rows.first().focus();
    await page.keyboard.press('End');
    const last = await rows.last().evaluate((name) => [name === document.activeElement, name.getBoundingClientRect().bottom]);
    step('the keyboard reaches the last one, and it is in view', last[0] && last[1] <= timeline.y + timeline.height + 1, told([last, timeline]));
    const drawn = () => page.evaluate(() => {
        const names = document.querySelector('#track-names');
        const canvas = document.querySelector('#timeline-canvas');
        const row = [...names.querySelectorAll('.vv-tracks__row')].at(-1).getBoundingClientRect();
        const { top, left } = canvas.getBoundingClientRect();
        const ratio = canvas.width / canvas.clientWidth;
        const { data } = canvas.getContext('2d').getImageData((104) * ratio, (row.top + row.height / 2 - top) * ratio, canvas.width - 104 * ratio, 1);
        let coloured = 0;
        for (let i = 0; i < data.length; i += 4) if (Math.max(data[i], data[i + 1], data[i + 2]) - Math.min(data[i], data[i + 1], data[i + 2]) > 60) coloured++;
        return [coloured, left];
    });
    step('its keyframes are beside it', (await eventually(drawn, ([coloured]) => coloured > 20))[0] > 20, told(await drawn()));
    await page.mouse.move(timeline.x + 400, timeline.y + 100);
    await page.mouse.wheel(0, -5000);
    await settled(page);
    step('the wheel scrolls the rows', await page.locator('#track-names').evaluate((names) => names.scrollTop) === 0);
    await axe(page, 'the names of the tracks', '.timeline-frames');
});

await finish();
