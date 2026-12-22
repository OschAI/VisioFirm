/**
 * The keyboard where it can do harm or nothing: edits around a save, other
 * layouts, keys of a video's several tasks, read-only tabs, what is being
 * drawn, every action against every kind of project, and how the keys and
 * tools look in a small window.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { createHash } from 'node:crypto';
import {
    axe, BASE, call, clearFocus, dialogOpen, editor, eventually, finish, layoutKey, login, openEditor, openVideo, press,
    problems, refused, RUN, session, snap, step,
} from './keyboard-lib.mjs';

const owner = await login('pwuser');
const mate = await login('mate');
const org = (await call(owner, 'POST', '/orgs', { name: `Edges ${RUN}` })).slug;
await call(owner, 'PUT', `/orgs/${org}/members`, { username: 'mate', role: 'editor' });
await call(owner, 'PUT', '/me/shortcuts', { shortcuts: {} });

/** A project with three 960x640 pictures. */
async function project(name, body) {
    const made = await call(owner, 'POST', '/projects', { name: `${name}${RUN}`, upload_id: null, org, ...body });
    if (!made.name) throw new Error(`${name}: ${JSON.stringify(made)}`);
    await owner.evaluate(async (folder) => {
        const form = new FormData();
        for (let i = 0; i < 3; i++) {
            const canvas = Object.assign(document.createElement('canvas'), { width: 960, height: 640 });
            const g = canvas.getContext('2d');
            g.fillStyle = `hsl(${200 + i * 30} 25% 75%)`;
            g.fillRect(0, 0, 960, 640);
            g.fillStyle = '#b4472e';
            g.fillRect(120, 160, 160, 110);
            form.append('files', await new Promise((done) => canvas.toBlob(done, 'image/png')), `shot_${i + 1}.png`);
        }
        await fetch(`/api/v1/projects/${folder}/images`, { method: 'POST', body: form });
    }, made.name);
    await eventually(() => call(owner, 'GET', `/projects/${made.name}/images/page?limit=10`), (p) => p.items?.length === 3);
    return made.name;
}

const task = (type, classes, name = type) => ({ key: type, name, type, classes });
const write = (name, image, annotations, path = 'annotations') =>
    call(owner, 'PUT', `/projects/${name}/images/${image}/${path}`, { draft: true, annotations });
const stored = async (name, image, page = owner) =>
    (await call(page, 'GET', `/projects/${name}/images/${image}/annotations`)).annotations.map((a) => a.label);
const chip = async (page) => (await page.locator('#save-chip').innerText()).replace(/\s+/g, ' ').trim();
const choose = (page, index) => page.evaluate(async (i) => {
    const g = await import('/static/js/globals.js');
    g.setSelectedAnnotation(g.annotations[i]);
}, index);
/** Problems since `from` that a test brought about itself. */
const expected = (from, pattern) =>
    problems.splice(from, problems.length, ...problems.slice(from).filter((text) => !pattern.test(text)));
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const tab = (page, text) => page.locator('#annotation-tabs .ma-tab', { hasText: text });
/** Follow the way out of the editor; true when it asks first, and then stay. */
async function leavingAsks(page) {
    await page.locator('a.dashboard').evaluate((link) => link.click());
    const asked = await eventually(() => page.locator('.vf-dialog:modal', { hasText: 'Leave with unsaved edits?' }).count()
        .catch(() => 0), (n) => n > 0);
    if (asked) await page.locator('.vf-dialog:modal button', { hasText: 'Stay' }).click();
    return Boolean(asked);
}

const BOXES = [{ label: 'car', bbox: [120, 160, 160, 110] }, { label: 'van', bbox: [380, 220, 120, 90] }];

/** A session that what an earlier one left unsaved does not hold back. */
const fresh = (name, run) => session(name, async () => {
    const before = problems.length;
    for (const page of [owner, mate]) await page.goto(`${BASE}/dashboard/`);
    expected(before, /beforeunload/);
    await run();
});

// ---------------------------------------------------------------- saves
async function savedEdits() {
    const before = problems.length;
    await call(owner, 'PATCH', '/me/preferences', { autosave: true });
    const name = await project('Saves', { setup_type: 'Bounding Box', classes: ['car', 'van', 'dog'] });
    for (const image of ['shot_1.png', 'shot_2.png']) await write(name, image, BOXES);
    await openEditor(owner, name);
    const page = owner;
    const labels = async () => (await editor(page)).labels;

    await choose(page, 1);
    await press(page, 'Control+d', 'Control+d', 'Control+s');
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
    await press(page, 'ArrowRight');
    await eventually(() => stored(name, 'shot_1.png'), (l) => same(l, ['dog', 'dog']));
    step('and are kept when the next image opens', same(await stored(name, 'shot_1.png'), ['dog', 'dog']),
        String(await stored(name, 'shot_1.png')));

    await eventually(async () => (await editor(page)).image === 'shot_2.png');
    await choose(page, 1);
    await press(page, 'Control+d', 'Control+s');
    await eventually(() => stored(name, 'shot_2.png'), (l) => l.length === 3);
    await eventually(() => chip(page), (text) => /^Saved/.test(text));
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
    await press(page, 'Control+d', 'Control+s');
    await eventually(() => chip(page), (text) => /^Saved/.test(text));
    await press(page, 'Control+z');
    await choose(page, 0);
    await press(page, '2');
    step('leaving the page with them asks first', await leavingAsks(page));
    await press(page, 'Control+z', 'Control+y', 'Control+s');
    await eventually(() => chip(page), (text) => /^Saved/.test(text));
    step('saved again, nothing is asked', same((await stored(name, 'shot_1.png')).sort(), (await labels()).sort()),
        `${await stored(name, 'shot_1.png')} ${await labels()}`);
    await call(page, 'PATCH', '/me/preferences', { autosave: true });
    // The page was left with edits on purpose.
    expected(before, /beforeunload/);
}

/** With autosave off, an image's unsaved edits belong to the tab they were made in. */
async function tabEdits() {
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
    await page.waitForTimeout(400);
    step('an image’s edits in Final are not edits of your own annotation',
        (await editor(page)).labels.length === 0 && /^Saved|^No /.test(await chip(page)), `${(await editor(page)).labels} ${await chip(page)}`);
    await press(page, 'Control+z');
    step('undo does not bring Final’s objects into it', (await editor(page)).labels.length === 0, String((await editor(page)).labels));
    step('leaving still asks about them', await leavingAsks(page));
    await tab(page, 'Final').click();
    const back = await eventually(async () => (await editor(page)).labels, (l) => l.length === 2);
    step('Final still has them', same(back, ['dog', 'van']) && !/^Saved/.test(await chip(page)), `${back} ${await chip(page)}`);
    await press(page, 'Control+s');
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
    await page.waitForTimeout(300);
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
    await page.waitForTimeout(500);
    step('quick arrows end on the image asked for last', (await editor(page)).image === 'shot_2.png' && same((await editor(page)).labels, ['car', 'dog']),
        JSON.stringify(await editor(page)));
    await choose(page, 0);
    await press(page, '2', 'Control+s');
    const final = await eventually(() => stored(name, 'shot_2.png'), (l) => l.includes('van'));
    const own = (await call(page, 'GET', `/projects/${name}/images/shot_2.png/sets`)).sets;
    step('an edit in someone’s empty tab is an edit of Final', same(final, ['van', 'dog']) && own.length === 0, `${final} ${JSON.stringify(own)}`);
}

const video = (page) => page.evaluate(async () => {
    const { globals } = await import('/static/js/video_globals.js');
    return {
        frame: globals.currentFrameIndex, objects: globals.annotations.length, mode: globals.mode, cls: globals.selectedClass,
        dirty: globals.dirty.size, id: globals.currentVideoId, drawing: globals.currentAnnotation?.points?.length ?? 0,
        events: (await import('/static/js/timelineItems.js')).timelineStore()?.events?.length ?? 0,
        labels: globals.annotations.map((a) => a.label),
    };
});
async function drag(page, selector, from, to) {
    const at = await page.locator(selector).boundingBox();
    const [cx, cy] = [at.x + at.width / 2, at.y + at.height / 2];
    await page.mouse.move(cx + from[0], cy + from[1]);
    await page.mouse.down();
    await page.mouse.move(cx + to[0], cy + to[1], { steps: 4 });
    await page.mouse.up();
}
async function clickAt(page, selector, ...points) {
    const at = await page.locator(selector).boundingBox();
    for (const [dx, dy] of points) {
        await page.mouse.move(at.x + at.width / 2 + dx, at.y + at.height / 2 + dy, { steps: 2 });
        await page.mouse.down();
        await page.mouse.up();
        await page.evaluate(() => new Promise(requestAnimationFrame));
    }
}
const frameBoxes = async (page, name, id, frame = 0) => {
    const frames = await call(page, 'GET', `/projects/${name}/videos/${id}/annotations`);
    return (frames.frames ?? frames)[frame]?.annotations ?? [];
};

/** A project of its own with the clip of a seeded one. */
async function videoProject(name, from, body) {
    const source = (await call(owner, 'GET', `/projects/${from}/videos`))[0];
    await openVideo(owner, from);
    const url = await owner.locator('.video-item').first().getAttribute('data-url');
    const data = await (await owner.context().request.get(`${BASE}${url}`)).body();
    const checksum = createHash('md5').update(data).digest('hex');
    const upload = await owner.evaluate(async ([from_, filename, md5]) => {
        const clip = await (await fetch(from_)).blob();
        const { upload_id } = await (await fetch('/api/v1/uploads', { method: 'POST' })).json();
        const send = async (method, path, fields) => {
            const form = new FormData();
            for (const [key, value] of Object.entries(fields)) form.append(key, value);
            const answer = await fetch(`/api/v1/uploads/${upload_id}/${path}`, { method, body: form });
            if (!answer.ok) throw new Error(`${path}: ${await answer.text()}`);
        };
        await send('PUT', 'chunks', { file_id: 'v', chunk_index: '0', chunk: clip });
        await send('POST', 'files', { file_id: 'v', filename, total_chunks: '1', checksum: md5 });
        return upload_id;
    }, [url, source.name, checksum]);
    const made = await call(owner, 'POST', '/projects', { name: `${name}${RUN}`, org, upload_id: upload, target_fps: 5, ...body });
    if (!made.name) throw new Error(`${name}: ${JSON.stringify(made)}`);
    await eventually(() => call(owner, 'GET', `/projects/${made.name}/videos`), (v) => v.length === 1);
    return made.name;
}

async function videoEdits() {
    const name = await videoProject('VideoSaves', 'VideoTracks', { setup_type: 'Video Detection', classes: ['box', 'van'] });
    const page = owner;
    await openVideo(page, name);
    const { id } = await video(page);
    await press(page, '1');
    for (const [from, to] of [[[-120, -80], [-50, -20]], [[60, 40], [130, 100]]]) {
        await press(page, 'r');
        await drag(page, '#video-canvas', from, to);
    }
    await press(page, 'Control+s');
    const saved = await eventually(() => frameBoxes(page, name, id), (b) => b.length === 2);
    step('two boxes of a frame are saved', saved.length === 2 && await eventually(async () => /^Draft saved|^Saved/.test(await chip(page))), await chip(page));
    await press(page, 'Control+z');
    step('undo past the save is unsaved in a video', (await video(page)).objects === 1 && !/saved/i.test((await chip(page)).replace('unsaved', '')), await chip(page));
    await press(page, 'r');
    await drag(page, '#video-canvas', [-100, 60], [-40, 110]);
    step('and one new box after it too', (await video(page)).objects === 2 && (await video(page)).dirty === 1, JSON.stringify(await video(page)));
    step('leaving the video with them asks first', await leavingAsks(page));
    await press(page, 'ArrowRight', 'Control+s');
    const mine = (await page.evaluate(async () => (await import('/static/js/video_globals.js')).globals.annotationMap[0]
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
    await page.waitForTimeout(300);
    await page.locator('.video-item').first().click();
    await page.waitForTimeout(400);
    await page.waitForFunction(() => document.querySelector('#loading-overlay')?.hidden);
    await page.waitForTimeout(400);
    step('a frame not sent yet is shown when its video opens again', (await video(page)).objects === 1, JSON.stringify(await video(page)));
    await page.unroute('**/api/v1/**/annotations*', route);
    step('and reaches the server', (await eventually(() => frameBoxes(page, name, id), (b) => b.length === 1)).length === 1);
    expected(known, /ERR_FAILED/);
}

// ------------------------------------------------------------------ a save while another is on its way
const pause = (ms) => new Promise((done) => setTimeout(done, ms));

/** Hold back, refuse or drop what the page sends to `url` with `method`, until the function returned is called. */
async function meddle(page, url, method, act) {
    const handler = (route) => (route.request().method() === method ? act(route) : route.fallback());
    await page.route(url, handler);
    return () => page.unroute(url, handler);
}
const later = (ms) => async (route) => {
    await pause(ms);
    await route.continue().catch(() => null);
};
const isSaved = (text) => /^(Draft saved|Saved)/.test(text);
const FRAMES = '**/api/v1/**/annotations*';

/** Slow, failed, repeated and overtaken saves of a video's frames. */
async function videoSaveOrder() {
    const name = await videoProject('VideoOrder', 'VideoTracks', { setup_type: 'Video Detection', classes: ['box', 'van'] });
    const page = owner;
    const known = problems.length;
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
    const settled = () => eventually(async () => isSaved(await chip(page)));
    const opened = async () => {
        await page.waitForFunction(() => document.querySelector('#loading-overlay')?.hidden);
        await page.waitForTimeout(300);
    };

    let sent = 0;
    page.on('request', (request) => { if (request.method() === 'PUT' && /\/annotations/.test(request.url())) sent += 1; });
    let release = await meddle(page, FRAMES, 'PUT', later(1500));
    await draw();
    await press(page, 'Control+s');
    await eventually(() => sent === 1);
    await draw();
    await press(page, 'Control+s');
    step('a save is not called done while a later one waits', !isSaved(await chip(page)), await chip(page));
    step('leaving the page meanwhile asks first', await leavingAsks(page));
    await settled();
    step('a second save of a frame goes after the first', await onServer() === 2 && sent === 2, `${await onServer()} boxes, ${sent} sent`);

    // Opened again while a save runs, with an edit more since.
    await draw();
    await press(page, 'Control+s');
    await eventually(() => sent === 3);
    await draw();
    await page.locator('.video-item').first().click();
    await page.waitForTimeout(200);
    await opened();
    step('a video opened again while it is saved shows every box', (await video(page)).objects === 4, JSON.stringify(await video(page)));
    await eventually(async () => await onServer() === 4);
    await settled();
    step('and the server has them', await onServer() === 4, String(await onServer()));

    // Accepting saves first, then reads the video again: what is drawn meanwhile stays.
    await draw();
    await page.locator('#accept-btn').click();
    await eventually(async () => (await chip(page)).startsWith('Saving'));
    await draw();
    await page.waitForTimeout(2500);
    step('a box drawn while the video is read again stays', (await video(page)).objects === 6 && !isSaved(await chip(page)),
        `${JSON.stringify(await video(page))} ${await chip(page)}`);
    await press(page, 'Control+s');
    await eventually(async () => await onServer() === 6);
    step('and is saved', await onServer() === 6, String(await onServer()));
    await settled();
    await release();

    // The network fails, then comes back.
    release = await meddle(page, FRAMES, 'PUT', (route) => route.abort());
    await draw();
    await press(page, 'Control+s');
    await eventually(async () => /retry/i.test(await chip(page)));
    await draw();
    await press(page, 'Control+s');
    await page.waitForTimeout(300);
    await release();
    await eventually(async () => await onServer() === 8);
    step('a failed save and the next one both arrive', await onServer() === 8 && await settled(), `${await onServer()} ${await chip(page)}`);

    // One frame the server refuses.
    refused.add(`PUT /api/v1/projects/${name}/videos/${id}/frames/0/annotations`);
    release = await meddle(page, '**/frames/0/annotations*', 'PUT', (route) =>
        route.fulfill({ status: 422, json: { error: 'invalid', detail: 'Not this one' } }));
    await press(page, 'Control+z', 'ArrowRight');
    await eventually(async () => (await video(page)).frame === 1);
    await draw();
    await press(page, 'Control+s');
    const second = await eventually(() => onServer(1), (n) => n === 1);
    step('a frame the server refuses does not hold the next one back', second === 1 && /Not saved/.test(await chip(page)), `${second} ${await chip(page)}`);
    await release();
    await page.locator('#save-chip').click();
    step('and goes with Retry', await eventually(async () => await onServer() === 7) && await settled(), `${await onServer()} ${await chip(page)}`);

    // While a video loads there is nothing of the one before to edit, or to save under its name.
    release = await meddle(page, `**/videos/${id}/frames*`, 'GET', later(1500));
    const before = sent;
    await page.locator('.video-item').first().click();
    await page.waitForTimeout(700);
    await press(page, 'Control+z', 'Delete', 'Control+s');
    await page.waitForTimeout(300);
    step('nothing is saved while a video loads', sent === before, `${sent - before} sent`);
    await opened();
    await release();
    step('and it opens as it was', (await video(page)).objects === 7, JSON.stringify(await video(page)));
    expected(known, /ERR_FAILED|422|beforeunload/);
}

/** The same for images: edits made while something about the image is on its way. */
async function imageSaveOrder() {
    const name = await project('Order', { setup_type: 'Bounding Box', classes: ['car', 'van', 'dog'] });
    for (const image of ['shot_1.png', 'shot_2.png']) await write(name, image, BOXES);
    const page = owner;
    const known = problems.length;
    const labels = async () => (await editor(page)).labels;
    const settled = () => eventually(async () => isSaved(await chip(page)));
    await call(page, 'PATCH', '/me/preferences', { autosave: true });

    // A save sends the image as it was when it was made, however late it goes.
    await openEditor(page, name);
    let release = await meddle(page, FRAMES, 'PUT', later(1200));
    await choose(page, 0);
    await press(page, '3', 'Control+s');
    await choose(page, 1);
    await press(page, '3', 'Control+s');
    await choose(page, 1);
    await press(page, '1');
    await eventually(async () => !(await chip(page)).startsWith('Saving'));
    await release();
    await press(page, 'Control+z');
    step('what the chip calls saved is what the server has', isSaved(await chip(page)) && same(await labels(), ['dog', 'dog'])
        && same(await stored(name, 'shot_1.png'), ['dog', 'dog']), `${await chip(page)} ${await labels()} / ${await stored(name, 'shot_1.png')}`);

    // The object in hand is still the one on the image after a save.
    await choose(page, 1);
    await press(page, 'Control+s');
    await settled();
    await press(page, '2');
    step('a class key after a save relabels the object in hand', same(await labels(), ['dog', 'van']), String(await labels()));
    await press(page, 'Control+s');
    await settled();

    // A tab picked while the next image is on its way keeps the image, and its place.
    release = await meddle(page, '**/images/shot_2.png/annotations*', 'GET', later(1200));
    await clearFocus(page);
    await press(page, 'ArrowRight');
    await page.waitForTimeout(150);
    await tab(page, 'My annotation').click();
    await page.waitForTimeout(1800);
    await release();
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
    release = await meddle(page, '**/images/shot_2.png/sets', 'GET', later(1200));
    const read = page.waitForRequest((request) => request.method() === 'GET' && request.url().endsWith('/shot_2.png/sets'));
    await press(page, 'Control+s');
    await read;
    await press(page, 'r');
    await drag(page, '#labeling-canvas', [40, -60], [130, 20]);
    await page.waitForTimeout(2200);
    await release();
    step('a box drawn while a submitted pass is read again stays', (await labels()).length === 2 && !isSaved(await chip(page)),
        `${await labels()} ${await chip(page)}`);
    await press(page, 'ArrowLeft');
    const pass = await eventually(async () => (await call(page, 'GET', `/projects/${name}/images/shot_2.png/sets`)).sets, (sets) => sets[0]?.objects === 2);
    step('and is kept on leaving', pass.length === 1 && pass[0].objects === 2 && same(await stored(name, 'shot_2.png'), ['car', 'van']),
        `${JSON.stringify(pass.map((set) => set.objects))} ${await stored(name, 'shot_2.png')}`);

    // The answer that a pass was started gets lost: the retry finds it.
    await eventually(async () => (await editor(page)).image === 'shot_1.png');
    release = await meddle(page, '**/images/shot_1.png/sets', 'POST', async (route) => {
        await route.fetch();
        await route.abort();
    });
    refused.add(`POST /api/v1/projects/${name}/images/shot_1.png/sets`);
    await press(page, 'r');
    await drag(page, '#labeling-canvas', [-150, -60], [-60, 20]);
    await press(page, 'Control+s');
    await eventually(async () => /retry/i.test(await chip(page)));
    await release();
    const started = await eventually(async () => (await call(page, 'GET', `/projects/${name}/images/shot_1.png/sets`)).sets, (sets) => sets[0]?.objects === 1);
    step('a pass whose start went unanswered is found again', started.length === 1 && started[0].objects === 1 && await settled(),
        `${JSON.stringify(started.map((set) => set.objects))} ${await chip(page)}`);

    // The text of a region comes after its box was saved.
    const lines = await project('Late', { setup_type: 'Text Recognition (OCR)', classes: ['title'] });
    await openEditor(page, lines);
    release = await meddle(page, '**/shot_1.png/ocr', 'POST', async (route) => {
        await pause(1200);
        await route.fulfill({ json: { text: 'Late words', regions: [{ text: 'Late words', confidence: 0.9, text_meta: { language: 'en' } }] } });
    });
    await press(page, '1', 'r');
    await drag(page, '#labeling-canvas', [-150, -60], [100, 0]);
    await press(page, 'Control+s');
    await settled();
    await eventually(() => page.evaluate(async () => (await import('/static/js/globals.js')).annotations[0]?.text === 'Late words'));
    step('text read after its box was saved is an unsaved edit', !isSaved(await chip(page)), await chip(page));
    await clearFocus(page);
    await press(page, 'ArrowRight');
    const words = async () => (await call(page, 'GET', `/projects/${lines}/images/shot_1.png/annotations`)).annotations.map((a) => a.text);
    step('and is saved on leaving', (await eventually(words, (w) => w[0] === 'Late words'))?.[0] === 'Late words', String(await words()));
    await release();
    expected(known, /ERR_FAILED|409|beforeunload/);
}

// ------------------------------------------------------------------ nothing of a read-only tab is written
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
        const g = await import('/static/js/globals.js');
        document.querySelectorAll('dialog:modal').forEach((dialog) => dialog.close());
        document.activeElement?.blur?.();
        g.setSelectedAnnotation(g.annotations[0]);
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
            const g = await import('/static/js/globals.js');
            g.setMode(mode);
            g.setSelectedClass('car');
            g.setSelectedAnnotation(null);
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
        const load = (file) => import(`/static/js/${file}.js`);
        const g = await load('globals');
        const core = await load('annotationCore');
        const [first] = g.annotations;
        g.setSelectedAnnotation(first ?? null);
        core.duplicateSelected();
        core.undo();
        const ocr = await load('ocrPanel');
        if (first) {
            (await load('objectPanel')).setAttribute(first, 'occluded', true);
            ocr.orderAnnotation(first);
            ocr.reorderLine(first, 1);
        }
        (await load('viewModes')).nudgeBox3D('up', false);
        (await load('viewModes')).markBox3DEdited();
        (await load('viewModes')).saveBox3DEdits();
        await (await load('box3dLift')).placeBox3D({ cx: 0, cy: 0, cz: 5, length: 1, width: 1, height: 1, yaw: 0, pitch: 0, roll: 0 }, 'car', g.currentEditKey);
        await (await load('sam')).segmentArea({ x: 200, y: 200 });
        await (await load('annotationTabs')).saveDraft();
        return core.pushToUndoStack();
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
    const release = await meddle(page, /\/segment(\/prepare)?$/, 'POST', (route) => route.fulfill({ json: outline }));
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
        await page.waitForTimeout(400);
        await clearFocus(page);
        const shown = () => page.evaluate(async () => JSON.stringify((await import('/static/js/globals.js')).annotations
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
        await page.waitForTimeout(900);
        page.off('request', watch);
        const after = await everything();
        step(`${kind}, ${view}: no edit is sent, or shown`, !may && at === 'shot_1.png' && writes.length === 0 && is === was && after === before,
            [at, may, ...new Set(writes), ...(is === was ? [] : [was, is]), ...(after === before ? [] : [before, after])].join(' ').slice(0, 1500));
    }
    await release();
    await page.setViewportSize(size);
    expected(known, /beforeunload/);
}

// --------------------------------------------------------------- layouts
async function layouts() {
    const name = await project('Layouts', { setup_type: 'Segmentation', classes: ['car', 'van'] });
    const page = owner;
    await openEditor(page, name);
    const combos = await page.evaluate(async () => {
        const { comboOf } = await import('/static/js/keys.js');
        const of = (key, code, held = {}) => comboOf(new KeyboardEvent('keydown', { key, code, ...held }));
        return [
            ['AZERTY ?', of('?', 'KeyM', { shiftKey: true }), '?'],
            ['AZERTY ,', of(',', 'KeyM'), ','],
            ['AZERTY a', of('a', 'KeyQ'), 'a'],
            ['Dvorak ;', of(';', 'KeyZ'), ';'],
            ['Dvorak \'', of('\'', 'KeyQ'), '\''],
            ['Dvorak .', of('.', 'KeyE'), '.'],
            ['Dvorak ,', of(',', 'KeyW'), ','],
            ['Dvorak Ctrl+,', of(',', 'KeyW', { ctrlKey: true }), 'ctrl+,'],
            ['Cyrillic я', of('\u044f', 'KeyZ', { ctrlKey: true }), 'ctrl+z'],
            ['Greek σ', of('\u03c3', 'KeyS'), 's'],
            ['Mac Option+F', of('\u0192', 'KeyF', { altKey: true }), 'alt+f'],
            ['Mac Option+W', of('\u2211', 'KeyW', { altKey: true }), 'alt+w'],
            ['AZERTY é', of('\u00e9', 'Digit2'), '2'],
            ['AZERTY Shift+2', of('2', 'Digit2', { shiftKey: true }), 'shift+2'],
            ['QWERTY ?', of('?', 'Slash', { shiftKey: true }), '?'],
        ].filter(([, got, wanted]) => got !== wanted).map(([what, got, wanted]) => `${what}: ${got}, not ${wanted}`);
    });
    step('a symbol is the character typed, a foreign letter its key', combos.length === 0, combos.join('; '));
    await layoutKey(page, { key: ',', code: 'KeyM' });
    step('AZERTY comma does not start SAM', (await editor(page)).mode !== 'magic', (await editor(page)).mode);
    await layoutKey(page, { key: '?', code: 'KeyM', shiftKey: true });
    step('AZERTY ? opens the card', await page.locator('#shortcuts-card').isVisible());
    await press(page, 'Escape');
    await page.goto(`${BASE}/settings/shortcuts`, { waitUntil: 'networkidle' });
    await page.locator('[data-shortcut="view.grid"] button').first().click();
    await page.waitForSelector('dialog.vf-record:modal');
    await layoutKey(page, { key: ';', code: 'KeyZ' });
    step('the key recorder reads the character too', (await page.locator('.vf-record__input').inputValue()) === ';',
        await page.locator('.vf-record__input').inputValue());
    await press(page, 'Escape');
    await openVideo(page, 'FieldsVideo');
    const before = (await video(page)).events;
    await layoutKey(page, { key: ',', code: 'KeyM' });
    await page.waitForTimeout(300);
    step('AZERTY comma marks no event', (await video(page)).events === before);
}

// ----------------------------------------------------- a video's several tasks
async function videoTasks() {
    const name = await videoProject('VideoKeys', 'VideoTracks', { setup_type: 'Video Detection', classes: ['box', 'van'] });
    const page = owner;
    const document = await call(page, 'GET', `/projects/${name}/schema`);
    delete document.version;
    document.tasks.push({ key: 'door', name: 'Door', type: 'event', classes: [{ name: 'box' }, { name: 'opens' }] });
    document.tasks[0].classes[0].hotkey = 'c';
    await call(page, 'PUT', `/projects/${name}/schema`, { document });
    await openVideo(page, name);
    step('a class shares its name with one of another task and keeps its key',
        (await page.locator('.class-tag[data-class="box"] kbd').textContent()) === 'C',
        await page.locator('.class-tag[data-class="box"] kbd').textContent());
    const was = (await video(page)).cls;
    await press(page, 'c');
    step('which picks it', (await video(page)).cls !== was && [was, (await video(page)).cls].includes('box'), `${was} ${(await video(page)).cls}`);
    const set = async (hotkey, taskKey, cls) => {
        const doc = await call(page, 'GET', `/projects/${name}/schema`);
        delete doc.version;
        doc.tasks.find((t) => t.key === taskKey).classes.find((c) => c.name === cls).hotkey = hotkey;
        refused.add(`PUT /api/v1/projects/${name}/schema`);
        const answer = await call(page, 'PUT', `/projects/${name}/schema`, { document: doc });
        refused.delete(`PUT /api/v1/projects/${name}/schema`);
        return answer.detail ?? 'accepted';
    };
    const event = await set('m', document.tasks[0].key, 'van');
    step('M stays the event key beside an event task', /Mark an event/.test(event), event);
    const unreachable = await set('v', 'door', 'opens');
    step('a class no key can pick takes none', /only those have a key/.test(unreachable), unreachable);
    await press(page, 'm');
    step('and M marks an event', await eventually(async () => (await video(page)).events === 1));
    await page.goto(`${BASE}/projects/${name}/settings`, { waitUntil: 'networkidle' });
    const keys = await page.evaluate(() => [...document.querySelectorAll('[data-class-key]')].map((b) => b.dataset.classKey));
    step('the builder offers keys only where they act', same(keys.sort(), ['box', 'van'].map((cls) => `${document.tasks[0].key}/${cls}`)), keys.join());
}

// ------------------------------------------------------------------ read only
async function readOnlyTabs() {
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
    await page.waitForTimeout(300);
    step('it leaves in someone else’s annotation', await page.locator('.vf-attr-mode').count() === 0);
    await clearFocus(page);
    await choose(page, 0);
    await press(page, 'a');
    step('and does not start there', await page.locator('.vf-attr-mode').count() === 0);
    const values = () => page.evaluate(async () => (await import('/static/js/globals.js')).annotations.map((a) => a.attributes?.occluded ?? null));
    await press(page, 'Alt+1', '1');
    const box = page.locator('#pane-object input[type="checkbox"]');
    step('its attributes are shown, not changed', await box.count() === 1 && await box.isDisabled() && (await values()).every((v) => v !== true),
        `${await box.count()} ${JSON.stringify(await values())}`);
    await snap(page, 'readonly-attributes');
    await axe(page, 'a read-only object’s attributes', '#pane-object');
    await page.evaluate(async () => {
        const g = await import('/static/js/globals.js');
        (await import('/static/js/objectPanel.js')).setAttribute(g.annotations[0], 'occluded', true);
    });
    step('nothing can set one, whoever asks', (await values()).every((v) => v !== true), JSON.stringify(await values()));
    await tab(page, 'Final').click();
}

// ------------------------------------------------------------- attribute mode
async function attributeModeEdges() {
    const name = await project('Shapes', { setup_type: 'Segmentation', classes: ['car', 'van'] });
    const document = await call(owner, 'GET', `/projects/${name}/schema`);
    delete document.version;
    for (const cls of document.tasks[0].classes) cls.attributes = [{ key: 'occluded', type: 'bool', hotkey: '1' }];
    await call(owner, 'PUT', `/projects/${name}/schema`, { document });
    const outline = (x, y) => [x, y, x + 150, y, x + 150, y + 100, x, y + 100];
    await write(name, 'shot_1.png', [{ label: 'car', segmentation: outline(120, 160) }]);
    await call(owner, 'PUT', `/projects/${name}/images/shot_1.png/predictions`, {
        predictions: [{ label: 'van', segmentation: outline(500, 300), confidence: 0.9 }] });
    const page = owner;
    await openEditor(page, name);
    const bar = page.locator('.vf-attr-mode');
    await press(page, 'a', 'p');
    await clickAt(page, '#labeling-canvas', [60, 60], [160, 60], [160, 140]);
    const drawing = () => page.evaluate(async () => (await import('/static/js/globals.js')).currentAnnotation?.points?.length ?? 0);
    const points = await drawing();
    await press(page, 'Escape');
    step('Esc closes the polygon being drawn, and the mode stays', points >= 3 && await drawing() === 0 && await bar.isVisible()
        && (await editor(page)).labels.length === 3, `${points} ${await drawing()} ${await bar.count()} ${(await editor(page)).labels}`);
    await press(page, 'Escape');
    step('the next Esc leaves the mode', await bar.count() === 0);
    await press(page, 'Control+z');
    await press(page, 'a');
    const at = await page.evaluate(async () => (await import('/static/js/globals.js')).annotations.findIndex((a) => a.isPreannotation));
    await choose(page, at);
    await press(page, '1');
    const set = await page.evaluate(async () => (await import('/static/js/globals.js')).annotations.map((a) => Boolean(a.attributes?.occluded)));
    step('a selected prediction is not set from the mode', at >= 0 && set.every((v) => !v), `${at} ${set}`);
    await press(page, 'Escape');

    const clip = await videoProject('VideoShapes', 'VideoTracks', { setup_type: 'Video Segmentation', classes: ['blob'] });
    const doc = await call(page, 'GET', `/projects/${clip}/schema`);
    delete doc.version;
    doc.tasks[0].classes[0].attributes = [{ key: 'occluded', type: 'bool', scope: 'frame', hotkey: '1' }];
    await call(page, 'PUT', `/projects/${clip}/schema`, { document: doc });
    await openVideo(page, clip);
    await press(page, '1', 'p');
    await clickAt(page, '#video-canvas', [-120, -80], [-40, -80], [-40, -20]);
    await press(page, 'Escape');
    step('a polygon is closed in the video', (await video(page)).objects === 1, JSON.stringify(await video(page)));
    await clickAt(page, '#video-canvas', [60, 60], [100, 60]);
    await press(page, 'Escape');
    step('two points are no outline: Esc lets them go', (await video(page)).drawing === 0 && (await video(page)).objects === 1,
        JSON.stringify(await video(page)));
    // The mode goes up to its object; the whole frame again leaves room to draw.
    await press(page, 'a', 'f', 'p');
    await clickAt(page, '#video-canvas', [40, 40], [140, 40], [140, 120]);
    const open = (await video(page)).drawing;
    await press(page, 'Escape');
    step('in attribute mode too, and the mode stays', open >= 3 && (await video(page)).objects === 2 && await bar.isVisible(),
        `${open} ${JSON.stringify(await video(page))} ${await bar.count()}`);
    await press(page, 'ArrowRight');
    await eventually(async () => (await video(page)).frame === 1);
    const empty = await eventually(() => bar.innerText(), (text) => /No objects/.test(text));
    step('an empty frame speaks of frames', /frame/i.test(empty) && !/image/i.test(empty), empty.replace(/\s+/g, ' '));
    await press(page, 'Escape');
}

// ------------------------------------------------------------------ the other tools
async function otherTools() {
    const page = owner;
    const known = problems.length;
    const text = await project('Lines', { setup_type: 'Text Recognition (OCR)', classes: ['title', 'price'] });
    await write(text, 'shot_1.png', [
        { label: 'title', bbox: [120, 100, 300, 60], text: 'One', reading_order: 1 },
        { label: 'price', bbox: [120, 300, 300, 60], text: 'Two', reading_order: 2 }]);
    const ocr = await call(page, 'GET', `/projects/${text}/schema`);
    delete ocr.version;
    ocr.tasks[0].classes[0].hotkey = 'q';
    refused.add(`PUT /api/v1/projects/${text}/schema`);
    const clash = structuredClone(ocr);
    clash.tasks[0].classes[0].hotkey = 'o';
    const answer = await call(page, 'PUT', `/projects/${text}/schema`, { document: clash });
    step('a text class cannot take the reading order key', /Reading order/.test(answer.detail ?? ''), JSON.stringify(answer).slice(0, 200));
    await call(page, 'PUT', `/projects/${text}/schema`, { document: ocr });
    await openEditor(page, text);
    await press(page, 'o');
    step('O takes the reading order tool', (await editor(page)).mode === 'order', (await editor(page)).mode);
    await press(page, 's');
    await choose(page, 1);
    await press(page, 'q');
    step('a class key relabels a line', same((await editor(page)).labels, ['title', 'title']), String((await editor(page)).labels));
    await press(page, 'Alt+ArrowUp');
    const order = await page.evaluate(async () => (await import('/static/js/globals.js')).annotations.map((a) => [a.text, a.readingOrder]));
    step('Alt+Up reads it earlier', order.find(([line]) => line === 'Two')[1] < order.find(([line]) => line === 'One')[1], JSON.stringify(order));
    await press(page, 'Shift+H');
    const line = page.locator('#pane-text textarea, #pane-text input[type="text"]').first();
    await page.locator('.ma-rail-btn[data-pane="text"]').click();
    const labels = (await editor(page)).labels;
    await line.fill('');
    await line.pressSequentially('qo1?');
    step('a transcription is typed, not run', (await line.inputValue()) === 'qo1?' && same((await editor(page)).labels, labels)
        && (await editor(page)).mode === 'select', `${await line.inputValue()} ${(await editor(page)).labels}`);
    await clearFocus(page);

    const pose = await project('Poses', { setup_type: 'Multi-task', tasks: [
        { ...task('keypoints', ['person']) }, task('box', ['car', 'van']), task('classification', ['sunny', 'rainy'])] });
    const skeleton = { name: 'Three', points: [{ name: 'a' }, { name: 'b' }, { name: 'c' }], edges: [[0, 1], [1, 2]], flip: [] };
    await call(page, 'PUT', `/projects/${pose}/classes/person/schema`, { attributes: [], skeleton, hotkey: 'q' });
    await openEditor(page, pose);
    await press(page, 'q', 'k');
    step('a keypoint class has a key', (await editor(page)).selectedClass === 'person' && (await editor(page)).mode === 'keypoints',
        JSON.stringify(await editor(page)));
    await press(page, 'o');
    await clickAt(page, '#labeling-canvas', [-60, -60]);
    await press(page, 'n');
    await clickAt(page, '#labeling-canvas', [60, 60]);
    await press(page, 'Escape');
    const joints = await page.evaluate(async () => (await import('/static/js/globals.js')).annotations.map((a) => a.keypoints?.map((k) => k[2])));
    step('O places one occluded, N skips the next', same(joints, [[1, 0, 2]]), JSON.stringify(joints));
    await press(page, 'Alt+2');
    step('Alt+2 is the second task', (await editor(page)).task === 'box');
    step('whose classes have the digits', (await page.locator('.class-tag[data-class="van"] kbd').textContent()) === '2');
    await press(page, 'Alt+3', '1');
    step('the third sets the image’s class', (await editor(page)).labels.includes('sunny'), String((await editor(page)).labels));
    step('where Select still picks the other tasks’ shapes', await page.locator('#select-mode').isVisible());
    await press(page, 'Control+z');

    await openVideo(page, 'VideoPose');
    const { id } = await video(page);
    await press(page, '1', 'Control+k');
    await page.keyboard.type('keypoints');
    await press(page, 'Enter');
    await eventually(async () => (await video(page)).mode === 'keypoints');
    await clickAt(page, '#video-canvas', [-40, -40]);
    await press(page, 'o');
    step('O is the occluded key while a pose is placed, not the range', await page.evaluate(async () =>
        (await import('/static/js/video_globals.js')).globals.selectedRange === null));
    await press(page, 'n');
    await clickAt(page, '#video-canvas', [40, 40]);
    await press(page, 'Escape');
    const posed = await page.evaluate(async () => (await import('/static/js/video_globals.js')).globals.annotations.at(-1)?.keypoints?.map((k) => k[2]));
    step('a video pose is placed from the keyboard too', posed?.[0] === 1 && posed[1] === 0 && posed[2] === 2, JSON.stringify(posed));
    await press(page, 'Control+z');
    await page.waitForTimeout(300);
    await call(page, 'DELETE', `/projects/VideoPose/annotations?video_id=${id}`);
    await openVideo(page, 'VideoPose');
    expected(known, /beforeunload/);
}

// ---------------------------------------------------------- every action, every project
const SHAPES = {
    'Bounding Box': { label: 'car', bbox: [120, 160, 160, 110] },
    'Oriented Bounding Box': { label: 'car', bbox: [120, 160, 160, 110], rotation: 10 },
    Segmentation: { label: 'car', segmentation: [120, 160, 280, 160, 280, 270, 120, 270] },
    Classification: { label: 'car' },
    'Text Recognition (OCR)': { label: 'car', bbox: [120, 160, 160, 110], text: 'One', reading_order: 1 },
    keypoints: { label: 'car', keypoints: [[120, 160, 2], [280, 270, 2]] },
    polyline: { label: 'car', points: [[120, 160], [280, 160], [280, 270]] },
    point: { label: 'car', points: [[200, 200]] },
};

/** The kinds of image project, a session's worth of actions at a time. */
const KINDS = {
    'boxes and outlines': ['Bounding Box', 'Oriented Bounding Box', 'Segmentation'],
    'classes, text and keypoints': ['Classification', 'Text Recognition (OCR)', 'keypoints'],
    'lines and points': ['polyline', 'point'],
};

async function everyImageAction(kinds) {
    for (const kind of kinds) {
        const shape = SHAPES[kind];
        const preset = /[A-Z]/.test(kind);
        const name = await project(`Every${kind.replace(/\W/g, '').slice(0, 12)}`, preset
            ? { setup_type: kind, classes: ['car', 'van'] } : { setup_type: 'Multi-task', tasks: [task(kind, ['car', 'van'])] });
        for (const image of ['shot_1.png', 'shot_2.png']) {
            const answer = await write(name, image, [shape, { ...shape, label: 'van' }].slice(0, kind === 'Classification' ? 1 : 2));
            if (answer.detail) throw new Error(`${kind}: ${JSON.stringify(answer)}`);
        }
        await runAll(kind, () => openEditor(owner, name), kind !== 'Classification');
    }
}

async function every3DAction() {
    const mask = await project('EveryMask', { setup_type: 'Semantic Segmentation', classes: ['car', 'van'] });
    await runAll('Semantic Segmentation', () => openEditor(owner, mask), false);
    for (const name of ['Yard3D', 'Room3D']) {
        const image = (await call(owner, 'GET', `/projects/${name}/images/page?limit=1`)).items[0].filename;
        const kept = (await call(owner, 'GET', `/projects/${name}/images/${image}/annotations`)).annotations;
        await write(name, image, [{ label: (await call(owner, 'GET', `/projects/${name}`)).classes[0],
                                    box3d: { cx: 0, cy: 0.4, cz: name === 'Yard3D' ? 6 : 0, length: 1, width: 1, height: 1, yaw: 0, pitch: 0, roll: 0 } }]);
        await runAll(name, async () => {
            await openImage(owner, name);
            await owner.waitForTimeout(1500);
        }, true);
        await write(name, image, kept);
    }
}

async function everyVideoAction() {
    for (const [name, has] of [['VideoTracks', true], ['VideoPose', false], ['FieldsVideo', false]]) {
        const { id } = (await call(owner, 'GET', `/projects/${name}/videos`))[0];
        await runAll(name, async () => {
            await openVideo(owner, name);
            if (!has) return;
            await press(owner, 'r');
            await drag(owner, '#video-canvas', [-120, -80], [-50, -20]);
        }, has);
        await openVideo(owner, name);
        await call(owner, 'DELETE', `/projects/${name}/annotations?video_id=${id}`);
    }
}

/** Each project is left with the edits its actions made. */
const leavingEdits = (run) => async () => {
    const before = problems.length;
    await run();
    expected(before, /beforeunload/);
};

/** An editor whose items are scenes or photographs, opened on its first. */
async function openImage(page, name) {
    await page.goto(`${BASE}/annotation/${name}`, { waitUntil: 'networkidle' });
    await page.locator('#viewport-btn-grid').focus();
    await page.keyboard.press('Enter');
    await eventually(() => page.evaluate(async () => (await import('/static/js/globals.js')).currentImageKey !== ''));
}

/** Everything an action can change that a person sees or the save sends. */
const shownState = async (page, id) => {
    // Where the camera of a 3D view stands shows in the picture alone, which software WebGL on a busy machine takes long to draw.
    const scene = page.locator('.view3d-stage > canvas').first();
    const picture = id.startsWith('view.zoom') && await scene.isVisible() ? createHash('md5').update(await scene.screenshot({ timeout: 120_000 })).digest('hex') : '';
    return picture + await page.evaluate(async () => {
        const isVideo = document.getElementById('video-canvas') !== null;
        const g = isVideo ? (await import('/static/js/video_globals.js')).globals : await import('/static/js/globals.js');
        const view = { ...g.viewport };
        const dom = [...document.body.querySelectorAll('*')].map((element) => [
            element.className?.baseVal ?? element.className, element.getAttribute('aria-pressed'), element.getAttribute('aria-expanded'),
            element.hidden, element.matches(':popover-open, dialog:modal'), element.tagName === 'INPUT' ? element.value : '',
        ].join('~')).join('|');
        return JSON.stringify([g.annotations, view, g.mode, g.currentImageIndex, g.currentFrameIndex, g.selectedRange, g.timelineZoom,
                               g.gridEnabled, isVideo ? g.currentVideo.paused : null, document.activeElement?.id, dom,
                               document.getElementById('pane-text')?.textContent]);
    });
};

/** What may rightly change nothing to see: a copy, a turn that waits for the mouse, a view, a tool, a pane, a range or a save that is as asked already. */
const QUIET = new Set(['edit.copy', 'edit.paste', 'object.rotate', 'view.reset', 'video.fit', 'tool.select', 'panel.object',
    'range.end', 'video.save']);

async function runAll(kind, open, selects) {
    const page = owner;
    await open();
    const offered = await page.evaluate(async () => {
        const { editorActions } = await import('/static/js/actions.js');
        return editorActions().filter((action) => !action.gesture).map((action) => action.id);
    });
    const thrown = [];
    /** The actions offered, and whether one changed anything in any of its runs. */
    const acted = new Map();
    const onError = (error) => thrown.push(error.message);
    page.on('pageerror', onError);
    const start = problems.length;
    for (const id of offered) {
        // Both with nothing in hand and with an object selected.
        for (const selected of selects ? [false, true] : [false]) {
            const ready = await page.evaluate(async ([action, pick]) => {
                const isVideo = document.getElementById('video-canvas') !== null;
                const { editorActions, isAvailable } = await import('/static/js/actions.js');
                if (isVideo) {
                    const v = await import('/static/js/video_globals.js');
                    v.selectAnnotation(pick ? v.globals.annotations[0] ?? null : null);
                } else {
                    const g = await import('/static/js/globals.js');
                    g.setSelectedAnnotation(pick ? g.annotations[0] ?? null : null);
                }
                const found = editorActions().find((entry) => entry.id === action);
                return Boolean(found && isAvailable(found));
            }, [id, selected]);
            if (!ready) continue;
            const before = await shownState(page, id);
            const errors = thrown.length;
            await page.evaluate(async (action) => (await import('/static/js/actions.js')).runAction(action), id)
                .catch((error) => thrown.push(`${id}: ${error.message.split('\n')[0]}`));
            await page.waitForTimeout(id.startsWith('video.') || id === 'tool.magic' ? 250 : 80);
            // What it changes may come from the server: wait for it, unless it may change nothing.
            const changed = async () => await shownState(page, id) !== before;
            const did = await changed() || (!acted.get(id) && !QUIET.has(id) && await eventually(changed));
            acted.set(id, acted.get(id) || did);
            if (thrown.length > errors && !thrown.at(-1).startsWith(id)) thrown.push(`(during ${id})`);
            await page.evaluate(() => {
                document.querySelectorAll('dialog:modal').forEach((dialog) => dialog.close());
                document.querySelectorAll('.modal.is-open :is(.close-btn, [data-close])').forEach((button) => button.click());
                window.dispatchEvent(new Event('blur'));
                document.activeElement?.blur?.();
            });
            if (['image.browse', 'image.approve', 'edit.delete', 'edit.undo', 'image.next'].includes(id)) await open();
        }
    }
    page.off('pageerror', onError);
    // The page errors are this check's to report.
    expected(start, /page error/);
    step(`${kind}: no action throws`, thrown.length === 0, thrown.join('; '));
    const idle = [...acted].filter(([id, did]) => !did && !QUIET.has(id)).map(([id]) => id);
    step(`${kind}: none is offered that does nothing`, idle.length === 0, idle.join(', '));
    await page.evaluate(() => document.querySelector('.shortcuts-sidebar')?.classList.remove('is-open'));
}

// ------------------------------------------------------------------ a small window
/** How far each part of `selector` sticks out of the box that clips it, and what covers its middle. */
const cut = (page, selector) => page.evaluate((wanted) => [...document.querySelectorAll(wanted)]
    .filter((element) => element.offsetParent !== null).map((element) => {
        const r = element.getBoundingClientRect();
        let out = 0;
        for (let box = element.parentElement; box; box = box.parentElement) {
            const style = getComputedStyle(box);
            if (style.overflowX === 'visible' && style.overflowY === 'visible') continue;
            const b = box.getBoundingClientRect();
            out = Math.max(out, b.left - r.left, r.right - b.right, b.top - r.top, r.bottom - b.bottom);
        }
        const over = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        const covered = !over || !(element.contains(over) || over.contains(element));
        return { text: (element.id || element.textContent).trim().slice(0, 30), out: Math.round(out), covered };
    }).filter((part) => part.out > 1 || part.covered), selector);

/** How often a 3D view is drawn while nothing happens, and when its box is selected. */
const sceneFrames = (page) => page.evaluate(async () => {
    const { annotations, setSelectedAnnotation } = await import('/static/js/globals.js');
    let calls = 0;
    const draw = WebGL2RenderingContext.prototype.drawArrays;
    WebGL2RenderingContext.prototype.drawArrays = function (...args) {
        calls++;
        return draw.apply(this, args);
    };
    const during = async (ms) => {
        const before = calls;
        await new Promise((done) => setTimeout(done, ms));
        return calls - before;
    };
    setSelectedAnnotation(null);
    await during(1000);
    const idle = await during(1000);
    setSelectedAnnotation(annotations[0]);
    const selected = await during(1000);
    WebGL2RenderingContext.prototype.drawArrays = draw;
    return { idle, selected };
});

/** A 3D scene is drawn again when something in it changes, and only then. */
async function stillScene() {
    const image = (await call(owner, 'GET', '/projects/Room3D/images/page?limit=1')).items[0].filename;
    const kept = (await call(owner, 'GET', `/projects/Room3D/images/${image}/annotations`)).annotations;
    const [label] = (await call(owner, 'GET', '/projects/Room3D')).classes;
    await write('Room3D', image, [{ label, box3d: { cx: 0, cy: 0.4, cz: 0, length: 1, width: 1, height: 1, yaw: 0, pitch: 0, roll: 0 } }]);
    await openImage(owner, 'Room3D');
    await owner.locator('.view3d-stage > canvas').first().waitFor();
    await owner.waitForTimeout(1500);
    const { idle, selected } = await sceneFrames(owner);
    step('a 3D scene nobody touches is not drawn again', idle === 0, `${idle} draws in a second`);
    step('it is drawn when its box is selected', selected > 0, `${selected} draws`);
    await write('Room3D', image, kept);
}

async function smallWindow() {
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
        await page.waitForTimeout(400);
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
            await page.waitForTimeout(350);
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
        await page.waitForTimeout(350);
        await snap1(page, `tabs-${width}`);
        await choose(page, 0);
        await page.waitForTimeout(200);
        const off = await centred(page, '#pane-object');
        step(`a checkbox is level with its label (${at})`, off.length === 0, off.join('; '));
        await wordsWhole(page, '#pane-object', at);
        await choose(page, null);
        await press(page, '1');
        step(`the ring of the class in hand is whole (${at})`, await ringWhole(page, '#class-tags-container .class-tag.selected'),
            JSON.stringify(await ringInfo(page, '#class-tags-container .class-tag.selected')));
        const rail = await cut(page, '.canvas-controls .control-btn');
        step(`every tool is whole (${at})`, rail.length === 0 || await scrollShown(page, '.canvas-controls'), JSON.stringify(rail));
        await snap1(page, `class-in-hand-${width}`);
    }
    await page.setViewportSize({ width: 1280, height: 720 });
    const caps = await page.evaluate(() => [...document.querySelectorAll('kbd')].filter((k) => k.offsetParent !== null && /.\+./.test(k.textContent)).map((k) => k.textContent));
    await press(page, 'Shift+H');
    await page.waitForTimeout(300);
    const more = await page.evaluate(() => [...document.querySelectorAll('kbd')].filter((k) => /.[+ ]./.test(k.textContent.replace(/^Page .*$/, ''))).map((k) => k.textContent));
    await press(page, 'a');
    await page.waitForTimeout(200);
    const mode = await page.evaluate(() => [...document.querySelectorAll('.vf-attr-mode kbd')].filter((k) => /.[+ ]./.test(k.textContent)).map((k) => k.textContent));
    step('a combination is one cap for each key, everywhere', caps.length + more.length + mode.length === 0, [...new Set([...caps, ...more, ...mode])].join(', '));
    await press(page, 'Escape');

    // The tooltip follows its control, or goes.
    await page.locator('#undo-btn').hover();
    await page.waitForSelector('.vf-tip:popover-open');
    const tipCaps = await page.evaluate(() => [...document.querySelectorAll('.vf-tip kbd')].map((k) => k.textContent));
    step('the tooltip draws its key the same way', same(tipCaps, ['Ctrl', 'Z']), tipCaps.join());
    // One shown by the focus, which no mouse takes away.
    await page.mouse.move(2, 2);
    await page.keyboard.press('Tab');
    await page.locator('#undo-btn').focus();
    await page.waitForSelector('.vf-tip:popover-open');
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForTimeout(250);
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
        await page.waitForTimeout(300);
        const parts = await cut(page, '#mask-bar > *, .canvas-controls .control-btn');
        step(`the label map’s tools are whole (${width}x${height})`, parts.length === 0, JSON.stringify(parts).slice(0, 500));
        const [submit, beside] = await page.evaluate(() => ['#approve-btn', '.wf-actions'].map((of) => {
            const r = document.querySelector(of).getBoundingClientRect();
            return (r.top + r.bottom) / 2;
        }));
        step(`Submit stays beside Skip and Next (${width}x${height})`, Math.abs(submit - beside) < 2, `${submit} ${beside}`);
        await snap1(page, `label-map-${width}`);
    }

    // The video editor.
    const clip = await videoProject('SmallVideo', 'VideoTracks', { setup_type: 'Video Detection', classes: ['box', 'van'] });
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
        await page.waitForTimeout(300);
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
        await snap1(page, `video-small-${width}`);
        await press(page, 'Control+z', 'Control+s');
        await eventually(() => chip(page), (text) => /^Saved/.test(text));
    }

    // More classes than the list shows: the one picked is in view, and stays there when the list gets shorter.
    const many = await videoProject('ManyLabels', 'VideoTracks', { setup_type: 'Video Detection',
                                                                    classes: Array.from({ length: 60 }, (_, i) => `label ${i + 1}`) });
    await page.setViewportSize({ width: 1440, height: 900 });
    await openVideo(page, many);
    await press(page, 'Control+k');
    await page.keyboard.type('label 45');
    await press(page, 'Enter');
    step('a class picked by name is scrolled into view in the video', await eventually(() => ringWhole(page, '.classes-bottom .selected')),
        JSON.stringify(await ringInfo(page, '.classes-bottom .selected')));
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.waitForTimeout(200);
    step('and stays in view in a smaller window', await eventually(() => ringWhole(page, '.classes-bottom .selected')),
        JSON.stringify(await ringInfo(page, '.classes-bottom .selected')));
}

async function snap1(page, name) {
    if (process.env.VF_SHOTS) await page.screenshot({ path: `${process.env.VF_SHOTS}/${name}.png` });
}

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

try {
    await fresh('edits around a save', savedEdits);
    await fresh('unsaved edits of each tab', tabEdits);
    await fresh('a video around a save', videoEdits);
    await fresh('video saves out of order', videoSaveOrder);
    await fresh('image saves out of order', imageSaveOrder);
    await fresh('other layouts', layouts);
    await fresh('keys of a video with several tasks', videoTasks);
    await fresh('read-only tabs', readOnlyTabs);
    // Label maps and 3D scenes keep one annotation per image: they have no such tabs.
    for (const kind of Object.keys(SHAPES)) await fresh(`nothing written, ${kind}`, () => nothingWritten(kind));
    await fresh('attribute mode beside drawing and predictions', attributeModeEdges);
    await fresh('OCR, keypoints and tasks', otherTools);
    for (const [some, kinds] of Object.entries(KINDS)) await fresh(`every action, ${some}`, leavingEdits(() => everyImageAction(kinds)));
    await fresh('every action, label maps and 3D', leavingEdits(every3DAction));
    await fresh('every action, videos', leavingEdits(everyVideoAction));
    await fresh('a 3D scene at rest', stillScene);
    await fresh('a small window', smallWindow);
} finally {
    await call(owner, 'PATCH', '/me/preferences', { autosave: true }).catch(() => null);
}
await finish();
