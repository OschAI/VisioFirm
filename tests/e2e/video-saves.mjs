/**
 * What the video editor does with work that the server refuses, cannot take
 * now, or cannot be reached for: it stays in the page, the rest is saved, and
 * the person is told which it is.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { call, chip, chipSays, finish, login, openVideo, press, problems, session, step } from './keyboard-lib.mjs';
import { deleteSelected, drag, onPicture, openClip, state, videoProject } from './video-lib.mjs';
import { eventually, settled } from './waits.mjs';

// Its modules are those of /dev/js/, which video-lib.mjs looks into.

const page = await login('pwuser');
// This suite says when it saves.
await call(page, 'PATCH', '/me/preferences', { autosave: false });
const told = JSON.stringify;
const note = (text) => page.locator('.vf-note', { hasText: text });
/** Draw a box; `key` picks its class, and pressed again lets go of it. */
const boxAt = async (x, y, key) => {
    if (key) await press(page, key);
    await drag(page, [x, y], [x + 60, y + 30]);
    await page.mouse.up();
};
/** The labels the server has, frame by frame: "0: van; 1: van". */
const stored = async ({ name, id }) => Object.entries(await call(page, 'GET', `/projects/${name}/videos/${id}/annotations`))
    .filter(([, { annotations }]) => annotations.length).map(([frame, { annotations }]) => `${frame}: ${annotations.map((a) => a.label)}`).join('; ');
/** Forget what the browser logs of the answers made to fail here. */
const expected = (from, pattern) => problems.splice(from, problems.length, ...problems.slice(from).filter((text) => !pattern.test(text)));

await session('a class that is no longer there', async () => {
    const from = problems.length;
    const project = await openClip(page, 'Gone');
    // A colleague removes it while the page is open.
    const doc = await call(page, 'GET', `/projects/${project.name}/schema`);
    delete doc.version;
    doc.tasks[0].classes = doc.tasks[0].classes.filter(({ name }) => name !== 'box');
    await call(page, 'PUT', `/projects/${project.name}/schema`, { document: doc, confirm: true });
    await press(page, 'r');
    await boxAt(20, 170, '1');
    await boxAt(120, 170, '2');
    await press(page, 'ArrowRight');
    await settled(page);
    await boxAt(20, 170);
    await press(page, 'Control+s');
    const all = await eventually(() => stored(project), (text) => text === '0: van; 1: van');
    step('all the rest is stored', all === '0: van; 1: van', all);
    step('the chip says that something is not', /^Not saved/.test(await chipSays(page, /^Not saved/)), await chip(page));
    const about = note('Not saved');
    step('and a note where, and why', /frame 0/i.test(await about.innerText()) && /Not a class of this project/.test(await about.innerText()), await about.innerText());
    const back = await state(page);
    await press(page, 'End');
    await about.getByRole('button', { name: 'Go to frame 0' }).click();
    await eventually(async () => (await state(page)).index === 0);
    await settled(page);
    const there = await state(page);
    step('it leads there, to the box itself', there.index === 0 && there.selected === 0 && there.boxes.length === 2, told([back, there]));
    step('whose panel says the same', /Not saved: Not a class of this project/.test(await page.locator('#video-object-panel').innerText()), await page.locator('#video-object-panel').innerText());
    await deleteSelected(page);
    await press(page, 'Control+s');
    step('without it, all is saved', /saved/i.test(await chipSays(page)) && !/^Not/.test(await chip(page)), await chip(page));
    step('and the note is gone', await note('Not saved').count() === 0);
    expected(from, /tracks|status of 4/);
});

await session('a server in trouble', async () => {
    const from = problems.length;
    const project = await openClip(page, 'Trouble');
    await press(page, 'r');
    await boxAt(20, 170, '1');
    await press(page, 'ArrowRight');
    await settled(page);
    await boxAt(20, 170, '2');
    const first = '**/frames/0/annotations';
    await page.route(first, (route) => (route.request().method() === 'PUT' ? route.fulfill({ status: 500, json: { detail: 'Broken' } }) : route.continue()));
    await press(page, 'Control+s');
    const all = await eventually(() => stored(project), (text) => text === '1: van');
    step('the other frame is stored', all === '1: van', all);
    const said = await chipSays(page, /retry/i);
    step('it is not called offline', /^Not saved · will retry/.test(said), said);
    await page.unroute(first);
    step('and tried again by itself', await eventually(() => stored(project), (text) => text === '0: box; 1: van') === '0: box; 1: van', await stored(project));

    await page.route('**/annotations', (route) => route.abort('internetdisconnected'));
    await boxAt(120, 170);
    await press(page, 'Control+s');
    step('a server that cannot be reached is', /^Offline · will retry/.test(await chipSays(page, /retry/i)), await chip(page));
    await page.unroute('**/annotations');
    await page.evaluate(() => window.dispatchEvent(new Event('online')));
    await eventually(() => stored(project), (text) => text === '0: box; 1: van,van');
    step('and gets it once it can', await stored(project) === '0: box; 1: van,van' && /saved/i.test(await chipSays(page)), await stored(project));
    expected(from, /500|DISCONNECTED/);
});

await session('an event that is not stored', async () => {
    const from = problems.length;
    const [{ id }] = await call(page, 'GET', '/projects/FieldsVideo/videos');
    const response = `/projects/FieldsVideo/items/${id}/response?set=0`;
    const events = async () => (await call(page, 'GET', response)).events.map(({ frame }) => frame).join();
    const shown = () => page.evaluate(async () => (await import('/dev/js/video.js')).editor.events.map(({ frame }) => frame).join());
    await call(page, 'PUT', `${response}&draft=true`, { values: {}, events: [], segments: [] });
    await openVideo(page, 'FieldsVideo');
    await page.locator('#video-fields-panel:not([hidden])').waitFor();
    const answers = '**/response?**';
    await page.route(answers, (route) => (route.request().method() === 'PUT' ? route.fulfill({ status: 500, json: { detail: 'Broken' } }) : route.continue()));
    await press(page, 'ArrowRight', 'm');
    const said = await chipSays(page, /retry/i);
    step('the chip says so', /^Not saved · will retry/.test(said), said);
    await page.locator('.video-item').first().click();
    await settled(page);
    await eventually(() => page.locator('#loading-overlay').isHidden());
    step('it is still there when the video is opened again', await eventually(shown, (all) => all === '1') === '1', await shown());
    await page.locator('.sidebar a.dashboard').evaluate((link) => link.click());
    const question = page.locator('.vf-dialog:modal');
    const asks = await question.waitFor().then(() => true, () => false);
    step('leaving asks first', asks);
    if (asks) await question.getByRole('button', { name: 'Stay' }).click();
    await page.unroute(answers);
    step('and it is sent again by itself', await eventually(events, (all) => all === '1') === '1', await events());
    step('which the chip says', /saved/i.test(await chipSays(page)) && !/^Not/.test(await chip(page)), await chip(page));

    // Someone else answers meanwhile: a save for good does not go over it unasked.
    const refuse = (route) => (route.request().method() === 'PUT' ? route.continue({ headers: { ...route.request().headers(), 'if-match': '"before"' } }) : route.continue());
    await page.route(answers, refuse);
    await press(page, 'ArrowRight', 'ArrowRight', 'm');
    const about = note('someone changed the fields of fields.mp4');
    await about.waitFor().catch(() => null);
    step('changed by someone else, there is a way out', await about.getByRole('button', { name: 'Overwrite' }).count() === 1, await page.locator('.vf-tray').innerText().catch(() => ''));
    await page.unroute(answers);
    await about.getByRole('button', { name: 'Overwrite' }).click().catch(() => null);
    step('that stores it', await eventually(events, (all) => all === '1,2') === '1,2', await events());

    // What a model found stays of its run when a person marks something beside it.
    const [{ task, label }] = (await call(page, 'GET', response)).events;
    const runs = async () => (await call(page, 'GET', response)).events.map((event) => event.run_id);
    await call(page, 'PUT', `${response}&draft=true`, { values: {}, events: [{ task, label, frame: 0, confidence: 0.6 }], origin: 'model:found', segments: [] });
    const [run] = await runs();
    await openVideo(page, 'FieldsVideo');
    await page.locator('#video-fields-panel:not([hidden])').waitFor();
    await press(page, 'ArrowRight', 'm');
    await eventually(events, (all) => all === '0,1');
    const kept = await runs();
    step("a model's event keeps its run when another is marked", Boolean(run) && kept.length === 2 && kept[0] === run && kept[1] === null, `${run}: ${kept}`);
    await call(page, 'PUT', `${response}&draft=true`, { values: {}, events: [], segments: [] });
    expected(from, /500|412|validate the fields/);
});

await session('an edge of a value moved half way', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'HalfWay');
    const at = `/projects/${project.name}/videos/${project.id}`;
    const doc = await call(page, 'GET', `/projects/${project.name}/schema`);
    delete doc.version;
    doc.tasks[0].classes[0].attributes = [{ key: 'pose', type: 'text', scope: 'frame' }];
    await call(page, 'PUT', `/projects/${project.name}/schema`, { document: doc });
    const { id: track_id } = await call(page, 'POST', `${at}/tracks`, { label: 'box' });
    for (let frame = 0; frame < 6; frame += 1) {
        await call(page, 'PUT', `${at}/frames/${frame}/annotations`, {
            annotations: [{ type: 'rect', label: 'box', bbox: [20, 170, 60, 40], track_id, attributes: { pose: frame < 3 ? 'sits' : 'stands' } }], draft: true,
        });
    }
    await openVideo(page, project.name);
    const edges = () => page.evaluate(async () => {
        const { editor } = await import('/dev/js/video.js');
        const { left, top } = editor.timeline.getBoundingClientRect();
        return editor.laneBoundaries().map((edge) => ({ frame: edge.frameNumber, x: left + edge.x, y: top + edge.y }));
    });
    const [edge] = await edges();
    // The later edge takes two requests: the second is refused.
    let asked = 0;
    await page.route('**/attributes**', (route) => {
        if (route.request().method() !== 'PATCH') return route.continue();
        asked += 1;
        return asked === 2 ? route.fulfill({ status: 400, json: { detail: 'Not now' } }) : route.continue();
    });
    const next = await page.evaluate(async () => {
        const { editor } = await import('/dev/js/video.js');
        return (editor.timeline.clientWidth - 104) / editor.frames.length;
    });
    await page.mouse.move(edge.x, edge.y);
    await page.mouse.down();
    await page.mouse.move(edge.x + next * 1.5, edge.y, { steps: 4 });
    await page.mouse.up();
    await note('Could not move').waitFor();
    const read = async () => told((await edges()).map(({ frame }) => frame));
    await settled(page);
    const shown = await read();
    await page.unroute('**/attributes**');
    await openVideo(page, project.name);
    step('the timeline shows what the server has', edge.frame === 3 && asked === 2 && shown === await read(), told([edge.frame, asked, shown, await read()]));
    expected(from, /400/);
});

await session('an object whose track got another class', async () => {
    const from = problems.length;
    const project = await openClip(page, 'Relabelled');
    await press(page, 'r');
    await boxAt(20, 170, '1');
    await boxAt(120, 170);
    await press(page, 'Control+s');
    await eventually(() => stored(project), (text) => text === '0: box,box');
    // A colleague relabels the second one's track while the page is open.
    const at = `/projects/${project.name}`;
    const { annotations } = (await call(page, 'GET', `${at}/videos/${project.id}/annotations`))[0];
    const { track_id } = annotations.find(({ bbox }) => Math.round(bbox[0]) === 120);
    await call(page, 'PATCH', `${at}/tracks/${track_id}`, { label: 'van' });
    await boxAt(220, 170);
    await press(page, 'ArrowRight');
    await settled(page);
    await boxAt(20, 170);
    await press(page, 'Control+s');
    const all = await eventually(() => stored(project), (text) => text.endsWith('1: box'));
    step('the other frame is stored, and this one as the colleague left it', all === '0: box,van; 1: box', all);
    const about = note('Not saved');
    // The class of its track is on the frame, which so is another one than was read here.
    const overwrite = async () => {
        await note('someone changed frame 0').getByRole('button', { name: 'Overwrite' }).click();
        await settled(page);
    };
    await overwrite();
    step('the reason is said', /Frame 0: The 'box' object names track \d+, which belongs to another class by now: 'van'/.test(await about.innerText()), await about.innerText());
    await about.getByRole('button', { name: 'Go to frame 0' }).click();
    await eventually(async () => (await state(page)).index === 0);
    await settled(page);
    const there = await state(page);
    step('it leads to that object, and the work is there', there.boxes.length === 3 && there.boxes[there.selected]?.startsWith('120,'), told(there));
    await deleteSelected(page);
    await press(page, 'Control+s');
    const mended = await eventually(() => stored(project), (text) => text === '0: box,box; 1: box');
    step('without it, the frame is stored', mended === '0: box,box; 1: box', mended);

    // Another one's track is relabelled: given that class, the object stays on its track.
    await press(page, 'Home');
    const again = (await call(page, 'GET', `${at}/videos/${project.id}/annotations`))[0].annotations.find(({ bbox }) => Math.round(bbox[0]) === 20);
    await call(page, 'PATCH', `${at}/tracks/${again.track_id}`, { label: 'van' });
    await boxAt(120, 170);
    await press(page, 'Control+s');
    await overwrite();
    await about.getByRole('button', { name: 'Go to frame 0' }).click();
    await settled(page);
    await page.locator('#video-object-panel select[aria-label="Class"]').selectOption('van');
    const followed = await eventually(() => stored(project), (text) => /van/.test(text) && text.startsWith('0: ') && text.split(';')[0].split(',').length === 3);
    const now = (await call(page, 'GET', `${at}/videos/${project.id}/annotations`))[0].annotations.find(({ bbox }) => Math.round(bbox[0]) === 20);
    step('given the class of its track, it is stored on it', followed.split(';')[0].split(',').length === 3 && now?.label === 'van' && now.track_id === again.track_id, `${followed} ${now?.track_id} ${again.track_id}`);
    expected(from, /status of 4|4(00|04|12) /);
});

await session('a stored object whose class is gone', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Stored');
    const at = `/projects/${project.name}`;
    const put = await call(page, 'PUT', `${at}/videos/${project.id}/frames/0/annotations`, { annotations: [{ type: 'rect', label: 'box', bbox: [20, 170, 60, 30] }], draft: true });
    if (put?.detail) throw new Error(told(put));
    const doc = await call(page, 'GET', `${at}/schema`);
    delete doc.version;
    doc.tasks[0].classes = doc.tasks[0].classes.filter(({ name }) => name !== 'box');
    await openVideo(page, project.name);
    await call(page, 'PUT', `${at}/schema`, { document: doc, confirm: true });
    await press(page, 'r');
    await boxAt(120, 170, '2');
    await press(page, 'Control+s');
    await note('Not saved').waitFor().catch(() => null);
    const panel = page.locator('#video-object-panel');
    const pick = async (index) => {
        await page.evaluate(async (which) => {
            const { editor } = await import('/dev/js/video.js');
            editor.select(editor.annotations[which]);
        }, index);
        return (await panel.innerText()).replace(/\s+/g, ' ');
    };
    const [refused, waits] = [await pick(0), await pick(1)];
    step('the object says why it is refused', /Not saved: Not a class of this project/.test(refused), refused);
    step('the other one that it waits for it', !/Not a class/.test(waits) && /waits for box/i.test(waits), waits);
    await pick(0);
    const others = await panel.locator('select[aria-label="Class"] option').allInnerTexts();
    step('another class can be given to it', others.includes('van'), others.join());
    await panel.locator('select[aria-label="Class"]').selectOption('van').catch(() => null);
    const all = await eventually(() => stored(project), (text) => text === '0: van,van');
    step('which frees the frame', all === '0: van,van', all);
    step('and nothing is said any more', /^(Draft s|S)aved/.test(await chipSays(page)) && await note('Not saved').count() === 0
        && !/Not saved/.test(await pick(0)) && !/waits/.test(await pick(1)), await chip(page));
    expected(from, /tracks|status of 4|40[04] /);
});

await session('an outline without area', async () => {
    const from = problems.length;
    const project = await openClip(page, 'Flat', { setup_type: 'Video Segmentation' });
    await press(page, 'p', '1');
    const outline = async (...points) => {
        for (const [x, y] of points) {
            await page.mouse.click(...await onPicture(page, x, y));
            await settled(page);
        }
        await press(page, 'Enter');
    };
    await outline([20, 40], [90, 40], [90, 110]);
    await outline([20, 200], [90, 200], [160, 200]);
    await press(page, 'Control+s');
    const about = note('Not saved');
    await about.waitFor().catch(() => null);
    const text = await about.innerText().catch(() => 'no note');
    step('the reason is said', /has no area/.test(text), text);
    await about.getByRole('button', { name: 'Go to frame 0' }).click();
    await settled(page);
    const there = await state(page);
    step('it leads to that outline', there.boxes.length === 2 && there.selected === 1, told(there));
    await deleteSelected(page);
    await press(page, 'Control+s');
    step('without it, the other is stored', await eventually(() => stored(project), (all) => all === '0: box') === '0: box', await stored(project));
    expected(from, /status of 4|400 /);
});

await session('a required field left empty', async () => {
    const project = await videoProject(page, 'Required');
    const doc = await call(page, 'GET', `/projects/${project.name}/schema`);
    delete doc.version;
    doc.fields = [{ key: 'weather', type: 'text', required: true }];
    await call(page, 'PUT', `/projects/${project.name}/schema`, { document: doc });
    await openVideo(page, project.name);
    await page.locator('#video-fields-panel:not([hidden])').waitFor();
    await settled(page);
    await press(page, 'r');
    await boxAt(20, 170, '1');
    await press(page, 'Control+s');
    await note('Fix the fields before saving').waitFor();
    const all = await eventually(() => stored(project), (text) => text === '0: box');
    step('does not keep the frames from being saved', all === '0: box', all);
});

await finish();
