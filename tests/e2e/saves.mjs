/**
 * Edits around a save, in the image and the video editor: what the save chip
 * says, what undo makes of what was saved, whose tab an edit belongs to, and
 * saves that are slow, refused, lost or overtaken.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `mate`.
 */
import {
    BOXES, choose, drag, expected, fresh, isSaved, leavingAsks, mate, owner, project,
    same, stored, tab, video, videoProject, write,
} from './edges-lib.mjs';
import { call, chip, chipSays, clearFocus, editor, finish, openEditor, openVideo, press, problems, refused, step, videoIn } from './keyboard-lib.mjs';
import { eventually, hold, holdAnswer, nothingFor, settled } from './waits.mjs';

await fresh('edits around a save', async () => {
    const before = problems.length;
    await call(owner, 'PATCH', '/me/preferences', { autosave: true });
    const name = await project('Saves', { setup_type: 'Bounding Box', classes: ['car', 'van', 'dog'] });
    for (const image of ['shot_1.png', 'shot_2.png']) await write(name, image, BOXES);
    await openEditor(owner, name);
    const page = owner;
    const labels = async () => (await editor(page)).labels;

    await choose(page, 1);
    await press(page, 'Control+d', 'Control+d', 'Control+Shift+S');
    await eventually(() => stored(name, 'shot_1.png'), (l) => l.length === 4);
    step('two copies are saved', same(await stored(name, 'shot_1.png'), ['car', 'van', 'van', 'van']) && /^Saved/.test(await chip(page)),
        `${await stored(name, 'shot_1.png')} ${await chip(page)}`);
    await press(page, 'Shift+H');
    await page.locator('#pane-history [data-entry="step-0"]').click();
    step('going back before the save is an unsaved change', /unsaved|edit/i.test(await chip(page)), await chip(page));
    await choose(page, 1);
    await press(page, '3');
    await choose(page, 0);
    await press(page, '3');
    step('as many new edits as steps back are still unsaved',
        same(await labels(), ['dog', 'dog']) && !/^Saved/.test(await chip(page)), `${await labels()} ${await chip(page)}`);
    await clearFocus(page);
    await press(page, 'Control+s', 'ArrowRight');
    await eventually(() => stored(name, 'shot_1.png'), (l) => same(l, ['dog', 'dog']));
    step('and Save stores them, though the next image opens at once', same(await stored(name, 'shot_1.png'), ['dog', 'dog']),
        String(await stored(name, 'shot_1.png')));

    await eventually(async () => (await editor(page)).image === 'shot_2.png');
    await choose(page, 1);
    await press(page, 'Control+d', 'Control+Shift+S');
    await eventually(() => stored(name, 'shot_2.png'), (l) => l.length === 3);
    await chipSays(page, /^Saved/);
    await press(page, 'Control+z');
    step('undo past a save is an unsaved change', !/^Saved/.test(await chip(page)), await chip(page));
    await press(page, 'Control+y');
    step('and redo is the saved state again', /^Saved/.test(await chip(page)) && (await labels()).length === 3, await chip(page));
    await press(page, 'Control+z');
    await choose(page, 0);
    await press(page, '3');
    step('one undo and one edit are unsaved', !/^Saved/.test(await chip(page)) && same(await labels(), ['dog', 'van']),
        `${await labels()} ${await chip(page)}`);
    await call(page, 'PATCH', '/me/preferences', { autosave: false });
    await openEditor(page, name);
    await choose(page, 1);
    await press(page, 'Control+d', 'Control+Shift+S');
    await chipSays(page, /^Saved/);
    await press(page, 'Control+z');
    await choose(page, 0);
    await press(page, '2');
    step('leaving the page with them asks first', await leavingAsks(page));
    await press(page, 'Control+z', 'Control+y', 'Control+Shift+S');
    await chipSays(page, /^Saved/);
    step('saved again, nothing is asked', same((await stored(name, 'shot_1.png')).sort(), (await labels()).sort()),
        `${await stored(name, 'shot_1.png')} ${await labels()}`);
    await call(page, 'PATCH', '/me/preferences', { autosave: true });
    // The page was left with edits on purpose.
    expected(before, /beforeunload/);
});

/** With autosave off, an image's unsaved edits belong to the tab they were made in. */
await fresh('unsaved edits of each tab', async () => {
    const name = await project('Tabs', { setup_type: 'Bounding Box', classes: ['car', 'van', 'dog'] });
    for (const image of ['shot_1.png', 'shot_2.png']) await write(name, image, BOXES);
    await call(owner, 'PATCH', '/me/preferences', { autosave: false });
    await openEditor(owner, name);
    const page = owner;
    await choose(page, 0);
    await press(page, '3');
    await press(page, 'ArrowRight');
    await eventually(async () => (await editor(page)).image === 'shot_2.png');
    await tab(page, 'My annotation').click();
    await eventually(() => tab(page, 'My annotation').getAttribute('aria-selected'), (v) => v === 'true');
    await clearFocus(page);
    await press(page, 'ArrowLeft');
    await eventually(async () => (await editor(page)).image === 'shot_1.png');
    await settled(page);
    step('an image’s edits in Final are not edits of your own annotation',
        (await editor(page)).labels.length === 0 && /^Saved|^No /.test(await chip(page)), `${(await editor(page)).labels} ${await chip(page)}`);
    await press(page, 'Control+z');
    step('undo does not bring Final’s objects into it', (await editor(page)).labels.length === 0, String((await editor(page)).labels));
    step('leaving still asks about them', await leavingAsks(page));
    await tab(page, 'Final').click();
    const back = await eventually(async () => (await editor(page)).labels, (l) => l.length === 2);
    step('Final still has them', same(back, ['dog', 'van']) && !/^Saved/.test(await chip(page)), `${back} ${await chip(page)}`);
    await press(page, 'Control+Shift+S');
    await eventually(() => stored(name, 'shot_1.png'), (l) => l[0] === 'dog');
    step('and they save there', same(await stored(name, 'shot_1.png'), ['dog', 'van']), String(await stored(name, 'shot_1.png')));
    await call(page, 'PATCH', '/me/preferences', { autosave: true });

    // A draft that waits for the network goes where it was made, whatever is shown when it is sent.
    await openEditor(page, name);
    await page.locator('#viewport-btn-annotation').click();
    await page.locator('#image-grid .vb-cell').nth(1).click();
    await eventually(async () => (await editor(page)).image === 'shot_2.png');
    await choose(page, 1);
    const route = (r) => (r.request().method() === 'PUT' ? r.fulfill({ status: 503, json: { error: 'down', detail: 'down' } }) : r.continue());
    refused.add(`PUT /api/v1/projects/${name}/images/shot_2.png/annotations`);
    const known = problems.length;
    await page.route('**/api/v1/**/annotations', route);
    await press(page, '3', 'ArrowRight');
    await eventually(async () => (await editor(page)).image === 'shot_3.png');
    await tab(page, 'My annotation').click();
    await settled(page);
    await page.unroute('**/api/v1/**/annotations', route);
    const late = await eventually(() => stored(name, 'shot_2.png'), (l) => l.includes('dog'));
    const sets = (await call(page, 'GET', `/projects/${name}/images/shot_2.png/sets`)).sets;
    step('a draft sent late lands in the tab it was made in', same(late, ['car', 'dog']) && sets.length === 0, `${late} ${JSON.stringify(sets)}`);
    // The browser logs the failures made here.
    expected(known, /503/);

    // Someone's tab shows Final on an image they have not annotated: that is what is edited there.
    const theirs = await call(mate, 'POST', `/projects/${name}/images/shot_1.png/sets`, { start: 'blank' });
    await call(mate, 'PUT', `/projects/${name}/sets/${theirs.id}/annotations`, { annotations: BOXES, submit: true });
    await openEditor(page, name);
    await tab(page, 'Mate').click();
    await eventually(() => tab(page, 'Mate').getAttribute('aria-selected'), (v) => v === 'true');
    // Two quick presses: the image asked for last is the one shown, whole.
    await press(page, 'ArrowRight', 'ArrowRight', 'ArrowLeft');
    await eventually(async () => (await editor(page)).image === 'shot_2.png');
    await settled(page);
    step('quick arrows end on the image asked for last', (await editor(page)).image === 'shot_2.png' && same((await editor(page)).labels, ['car', 'dog']),
        JSON.stringify(await editor(page)));
    await choose(page, 0);
    await press(page, '2', 'Control+Shift+S');
    const final = await eventually(() => stored(name, 'shot_2.png'), (l) => l.includes('van'));
    const own = (await call(page, 'GET', `/projects/${name}/images/shot_2.png/sets`)).sets;
    step('an edit in someone’s empty tab is an edit of Final', same(final, ['van', 'dog']) && own.length === 0, `${final} ${JSON.stringify(own)}`);
});

const frameBoxes = async (page, name, id, frame = 0) => {
    const frames = await call(page, 'GET', `/projects/${name}/videos/${id}/annotations`);
    return (frames.frames ?? frames)[frame]?.annotations ?? [];
};

await fresh('a video around a save', async () => {
    const name = await videoProject('VideoSaves', { setup_type: 'Video Detection', classes: ['box', 'van'] });
    const page = owner;
    await call(page, 'PATCH', '/me/preferences', { autosave: false });
    await openVideo(page, name);
    const { id } = await video(page);
    await press(page, '1');
    for (const [from, to] of [[[-120, -80], [-50, -20]], [[60, 40], [130, 100]]]) {
        await press(page, 'r');
        await drag(page, '#video-canvas', from, to);
    }
    await press(page, 'Control+s');
    const saved = await eventually(() => frameBoxes(page, name, id), (b) => b.length === 2);
    step('two boxes of a frame are saved', saved.length === 2 && isSaved(await chipSays(page)), await chip(page));
    await press(page, 'Control+z');
    step('undo past the save is unsaved in a video', (await video(page)).objects === 1 && !/saved/i.test((await chip(page)).replace('unsaved', '')), await chip(page));
    await press(page, 'r');
    await drag(page, '#video-canvas', [-100, 60], [-40, 110]);
    step('and one new box after it too', (await video(page)).objects === 2 && (await video(page)).dirty === 1, JSON.stringify(await video(page)));
    step('leaving the video with them asks first', await leavingAsks(page));
    await press(page, 'ArrowRight', 'Control+s');
    const mine = (await page.evaluate(async () => (await import('/dev/js/video.js')).editor.all[0]
        .map((a) => Math.round(a.x)).sort()));
    const kept = await eventually(async () => (await frameBoxes(page, name, id)).map((a) => Math.round(a.bbox[0])).sort(), (x) => same(x, mine));
    step('the save has what the frame shows', same(kept, mine), `${kept} / ${mine}`);

    // The network fails, the video is opened again: the frame waiting to be sent is the one shown.
    const known = problems.length;
    const route = (r) => (r.request().method() === 'PUT' ? r.abort() : r.continue());
    await page.route('**/api/v1/**/annotations*', route);
    await press(page, 'ArrowLeft');
    await eventually(async () => (await video(page)).frame === 0);
    await press(page, 'Control+z', 'Control+s');
    await settled(page);
    await page.locator('.video-item').first().click();
    await videoIn(page);
    step('a frame not sent yet is shown when its video opens again', (await video(page)).objects === 1, JSON.stringify(await video(page)));
    await page.unroute('**/api/v1/**/annotations*', route);
    step('and reaches the server', (await eventually(() => frameBoxes(page, name, id), (b) => b.length === 1)).length === 1);
    expected(known, /ERR_FAILED/);
});

/** Hold back, refuse or drop what the page sends to `url` with `method`, until the function returned is called. */
async function meddle(page, url, method, act) {
    const handler = (route) => (route.request().method() === method ? act(route) : route.fallback());
    await page.route(url, handler);
    return () => page.unroute(url, handler);
}

const FRAMES = '**/api/v1/**/annotations*';

/** Slow, failed, repeated and overtaken saves of a video's frames. */
await fresh('video saves out of order', async () => {
    const name = await videoProject('VideoOrder', { setup_type: 'Video Detection', classes: ['box', 'van'] });
    const page = owner;
    const known = problems.length;
    await call(page, 'PATCH', '/me/preferences', { autosave: false });
    await openVideo(page, name);
    const { id } = await video(page);
    await press(page, '1');
    const spots = [[-150, -90], [-60, -90], [30, -90], [120, -90], [-150, 30], [-60, 30], [30, 30], [120, 30]];
    let drawn = 0;
    const draw = async () => {
        const [x, y] = spots[drawn++ % spots.length];
        await press(page, 'r');
        await drag(page, '#video-canvas', [x, y], [x + 40, y + 35]);
    };
    const onServer = async (frame = 0) => (await frameBoxes(page, name, id, frame)).length;
    const allSaved = async () => isSaved(await chipSays(page));

    let sent = 0;
    page.on('request', (request) => { if (request.method() === 'PUT' && /\/annotations/.test(request.url())) sent += 1; });
    let saving = await hold(page, FRAMES, { method: 'PUT' });
    await draw();
    await press(page, 'Control+s');
    await saving.asked;
    await draw();
    await press(page, 'Control+s');
    await settled(page);
    step('a save is not called done while a later one waits', !isSaved(await chip(page)), await chip(page));
    step('leaving the page meanwhile asks first', await leavingAsks(page));
    await saving.release();
    await allSaved();
    step('a second save of a frame goes after the first', await onServer() === 2 && sent === 2, `${await onServer()} boxes, ${sent} sent`);

    // Opened again while a save runs, with an edit more since.
    saving = await hold(page, FRAMES, { method: 'PUT' });
    await draw();
    await press(page, 'Control+s');
    await saving.asked;
    await draw();
    await page.locator('.video-item').first().click();
    await settled(page);
    await saving.release();
    await videoIn(page);
    step('a video opened again while it is saved shows every box', (await video(page)).objects === 4, JSON.stringify(await video(page)));
    await eventually(async () => await onServer() === 4);
    await allSaved();
    step('and the server has them', await onServer() === 4, String(await onServer()));

    // Accepting saves first, then reads the video again: what is drawn meanwhile stays.
    await draw();
    saving = await hold(page, FRAMES, { method: 'PUT' });
    await page.locator('#accept-btn').click();
    await eventually(async () => (await chip(page)).startsWith('Saving'));
    await draw();
    await saving.release();
    step('a box drawn while the video is read again stays', (await video(page)).objects === 6 && !isSaved(await chip(page)),
        `${JSON.stringify(await video(page))} ${await chip(page)}`);
    await press(page, 'Control+s');
    await eventually(async () => await onServer() === 6);
    step('and is saved', await onServer() === 6, String(await onServer()));
    await allSaved();

    // The network fails, then comes back.
    let release = await meddle(page, FRAMES, 'PUT', (route) => route.abort());
    await draw();
    await press(page, 'Control+s');
    await eventually(async () => /retry/i.test(await chip(page)));
    await draw();
    await press(page, 'Control+s');
    await settled(page);
    step('a box drawn after a failed save is there', (await video(page)).objects === 8, JSON.stringify(await video(page)));
    await release();
    await eventually(async () => await onServer() === 8);
    step('a failed save and the next one both arrive', await onServer() === 8 && await allSaved(), `${await onServer()} ${await chip(page)}`);

    // One frame the server refuses.
    refused.add(`PUT /api/v1/projects/${name}/videos/${id}/frames/0/annotations`);
    release = await meddle(page, '**/frames/0/annotations*', 'PUT', (route) =>
        route.fulfill({ status: 422, json: { error: 'invalid', detail: 'Not this one' } }));
    await press(page, 'Control+z', 'ArrowRight');
    await eventually(async () => (await video(page)).frame === 1);
    await settled(page);
    await draw();
    await press(page, 'Control+s');
    const second = await eventually(() => onServer(1), (n) => n === 1);
    step('a frame the server refuses does not hold the next one back', second === 1 && /Not saved/.test(await chip(page)), `${second} ${await chip(page)}`);
    await release();
    await page.locator('#save-chip').click();
    step('and goes with Retry', await eventually(async () => await onServer() === 7) && await allSaved(), `${await onServer()} ${await chip(page)}`);

    // While a video loads there is nothing of the one before to edit, or to save under its name.
    const frames = await hold(page, `**/videos/${id}/frames*`, { method: 'GET' });
    const before = sent;
    await page.locator('.video-item').first().click();
    await frames.asked;
    await press(page, 'Control+z', 'Delete', 'Control+s');
    await settled(page);
    step('nothing is saved while a video loads', sent === before, `${sent - before} sent`);
    await frames.release();
    await videoIn(page);
    step('and it opens as it was', (await video(page)).objects === 7, JSON.stringify(await video(page)));
    expected(known, /ERR_FAILED|422|beforeunload/);
});

/** The same for images: edits made while something about the image is on its way. */
await fresh('image saves out of order', async () => {
    const name = await project('Order', { setup_type: 'Bounding Box', classes: ['car', 'van', 'dog'] });
    for (const image of ['shot_1.png', 'shot_2.png']) await write(name, image, BOXES);
    const page = owner;
    const known = problems.length;
    const labels = async () => (await editor(page)).labels;
    const allSaved = async () => isSaved(await chipSays(page));
    await call(page, 'PATCH', '/me/preferences', { autosave: true });

    // A save sends the image as it was when it was made, however late it goes.
    await openEditor(page, name);
    const saving = await hold(page, FRAMES, { method: 'PUT' });
    await choose(page, 0);
    await press(page, '3', 'Control+Shift+S');
    await choose(page, 1);
    await press(page, '3', 'Control+Shift+S');
    await choose(page, 1);
    await press(page, '1', 'Control+s');
    await saving.release();
    await eventually(async () => same(await stored(name, 'shot_1.png'), ['dog', 'car']));
    await allSaved();
    await press(page, 'Control+z', 'Control+s');
    step('what the chip calls saved is what the server has', await allSaved() && same(await labels(), ['dog', 'dog'])
        && same(await stored(name, 'shot_1.png'), ['dog', 'dog']), `${await chip(page)} ${await labels()} / ${await stored(name, 'shot_1.png')}`);

    // The object in hand is still the one on the image after a save.
    await choose(page, 1);
    await press(page, 'Control+Shift+S');
    await allSaved();
    await press(page, '2');
    step('a class key after a save relabels the object in hand', same(await labels(), ['dog', 'van']), String(await labels()));
    await press(page, 'Control+Shift+S');
    await allSaved();

    // Read again while a save is on its way: what the server had before it is no news.
    await choose(page, 1);
    await press(page, '3');
    const own = await hold(page, FRAMES, { method: 'PUT' });
    let sent = 0;
    page.on('request', (request) => { if (request.method() === 'PUT' && /shot_1.*annotations/.test(request.url())) sent += 1; });
    await press(page, 'Control+Shift+S');
    await own.asked;
    await settled(page);
    step('it is not called saved before the server has it', !isSaved(await chip(page)), await chip(page));
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('vf:annotations-changed', { detail: { tool: 'undo' } })));
    await page.locator('.vf-note', { hasText: 'The assistant changed this project' }).getByRole('button', { name: 'Reload' }).click();
    await settled(page);
    await own.release();
    step('an image reloaded while it is saved shows what is saved', await allSaved() && same(await labels(), ['dog', 'dog'])
        && same(await stored(name, 'shot_1.png'), ['dog', 'dog']), `${await labels()} / ${await stored(name, 'shot_1.png')}`);
    // Longer than `settled` waits for a timer.
    await nothingFor(1500);
    step('and it is sent once', sent === 1, `${sent} times`);

    // Left while it is saved, and opened again: read before the save is through, and heard of after it.
    await choose(page, 1);
    await press(page, '1');
    const left = await hold(page, FRAMES, { method: 'PUT' });
    await clearFocus(page);
    await press(page, 'Control+s', 'ArrowRight');
    await left.asked;
    await eventually(async () => (await editor(page)).image === 'shot_2.png');
    const older = await holdAnswer(page, '**/images/shot_1.png/annotations*', { method: 'GET' });
    await press(page, 'ArrowLeft');
    await older.asked;
    await left.release();
    await older.release();
    await eventually(async () => (await editor(page)).image === 'shot_1.png');
    step('an image opened again while it is saved shows what is saved', await allSaved() && same(await labels(), ['dog', 'car'])
        && same(await stored(name, 'shot_1.png'), ['dog', 'car']), `${await labels()} / ${await stored(name, 'shot_1.png')}`);

    // A tab picked while the next image is on its way keeps the image, and its place.
    const opening = await hold(page, '**/images/shot_2.png/annotations*', { method: 'GET' });
    await clearFocus(page);
    await press(page, 'ArrowRight');
    await opening.asked;
    await tab(page, 'My annotation').click();
    await settled(page);
    await opening.release();
    const kept = await editor(page);
    await clearFocus(page);
    await press(page, 'ArrowRight');
    await eventually(async () => (await editor(page)).image !== kept.image);
    const next = await editor(page);
    step('a tab picked while the next image loads skips none', kept.image === 'shot_1.png' && kept.index === 0 && next.image === 'shot_2.png' && next.index === 1,
        `${kept.image}@${kept.index}, then ${next.image}@${next.index}`);

    // Submitting reads the pass again: a box drawn meanwhile stays.
    await press(page, '1', 'r');
    await drag(page, '#labeling-canvas', [-150, -60], [-60, 20]);
    const reading = await hold(page, '**/images/shot_2.png/sets', { method: 'GET' });
    await press(page, 'Control+Shift+S');
    await reading.asked;
    await press(page, 'r');
    await drag(page, '#labeling-canvas', [40, -60], [130, 20]);
    await reading.release();
    step('a box drawn while a submitted pass is read again stays', (await labels()).length === 2 && !isSaved(await chip(page)),
        `${await labels()} ${await chip(page)}`);
    await press(page, 'ArrowLeft');
    // A draft would take the submission back: the image is marked, and its box stays in the page until Save.
    const marked = await eventually(() => page.locator('#image-strip .is-unsaved').count(), (count) => count === 1);
    await eventually(async () => (await editor(page)).image === 'shot_1.png');
    await press(page, 'ArrowRight');
    await eventually(async () => (await labels()).length === 2);
    await press(page, 'Control+s');
    const pass = await eventually(async () => (await call(page, 'GET', `/projects/${name}/images/shot_2.png/sets`)).sets, (sets) => sets[0]?.objects === 2);
    await allSaved();
    await press(page, 'ArrowLeft');
    step('and is kept on leaving, for Save', marked === 1 && pass.length === 1 && pass[0].objects === 2 && same(await stored(name, 'shot_2.png'), ['car', 'van']),
        `${JSON.stringify(pass.map((set) => set.objects))} ${await stored(name, 'shot_2.png')}`);

    // The answer that a pass was started gets lost: the retry finds it.
    await eventually(async () => (await editor(page)).image === 'shot_1.png');
    const release = await meddle(page, '**/images/shot_1.png/sets', 'POST', async (route) => {
        await route.fetch();
        await route.abort();
    });
    refused.add(`POST /api/v1/projects/${name}/images/shot_1.png/sets`);
    await press(page, 'r');
    await drag(page, '#labeling-canvas', [-150, -60], [-60, 20]);
    await press(page, 'Control+Shift+S');
    await eventually(async () => /retry/i.test(await chip(page)));
    await release();
    const started = await eventually(async () => (await call(page, 'GET', `/projects/${name}/images/shot_1.png/sets`)).sets, (sets) => sets[0]?.objects === 1);
    step('a pass whose start went unanswered is found again', started.length === 1 && started[0].objects === 1 && await allSaved(),
        `${JSON.stringify(started.map((set) => set.objects))} ${await chip(page)}`);

    // The text of a region comes after its box was saved.
    const lines = await project('Late', { setup_type: 'Text Recognition (OCR)', classes: ['title'] });
    await openEditor(page, lines);
    const text = { text: 'Late words', regions: [{ text: 'Late words', confidence: 0.9, text_meta: { language: 'en' } }] };
    const recognising = await hold(page, '**/shot_1.png/ocr', { method: 'POST', answer: (route) => route.fulfill({ json: text }) });
    await press(page, '1', 'r');
    await drag(page, '#labeling-canvas', [-150, -60], [100, 0]);
    await press(page, 'Control+Shift+S');
    await allSaved();
    await recognising.release();
    await eventually(() => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations[0]?.text === 'Late words'));
    const words = async () => (await call(page, 'GET', `/projects/${lines}/images/shot_1.png/annotations`)).annotations.map((a) => a.text);
    await settled(page);
    step('text read after its box was approved waits for Save', /^1 unsaved/.test(await chip(page)) && !(await words())[0], `${await words()} ${await chip(page)}`);
    await press(page, 'Control+s');
    step('which stores it', (await eventually(words, (w) => w[0] === 'Late words'))?.[0] === 'Late words', String(await words()));
    expected(known, /ERR_FAILED|409|beforeunload/);
});

await finish();
