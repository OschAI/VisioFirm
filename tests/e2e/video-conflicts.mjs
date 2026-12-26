/**
 * Two people on the frames of one video: what one of them stored is never
 * written over by the other's page unasked, and nobody is asked about their
 * own work.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `outsider`.
 */
import { call, chip, finish, openVideo, press, problems, session, step } from './keyboard-lib.mjs';
import {
    page, mate, org, told, FRAMES, question, answer, expected, at, box, stored, has, put, boxes, draw, goTo, save, asks, online, lost, quiet,
} from './two-videos-lib.mjs';
import { deleteSelected, drag, onPicture, state, videoProject } from './video-lib.mjs';
import { eventually, hold, settled } from './waits.mjs';

// Its modules are those of /dev/js/, which video-lib.mjs looks into.

await session('two pages on one video', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'TwoPages', { org });
    await Promise.all([openVideo(page, project.name), openVideo(mate, project.name)]);
    await draw(page, 20, 170);
    await save(page);
    await goTo(mate, 1);
    await draw(mate, 100, 170);
    await save(mate);
    step('on different frames, both are stored', (await has(project, 0, '20,170'))[0] && (await has(project, 1, '100,170'))[0]
        && await quiet(page) && await quiet(mate), told([await chip(page), await chip(mate)]));

    // The mate's page has frame 0 empty, this one frame 1.
    await goTo(mate, 0);
    await draw(mate, 200, 170);
    await save(mate);
    step('on a frame both had empty, the second is asked', await asks(mate) === 1, await chip(mate));
    step('about the frame', /frame 0 of/.test(await question(mate).innerText()), await question(mate).innerText());
    step('and the first one\'s box is there', ...await has(project, 0, '20,170'));
    await save(mate);
    step('also when saved again', await asks(mate) === 1 && await stored(project, 0) === '20,170', await stored(project, 0));
    await answer(mate, 'Overwrite');
    step('"Overwrite" stores the second\'s', ...await has(project, 0, '200,170'));
    await draw(mate, 200, 60);
    await save(mate);
    step('and the next edit goes through', (await has(project, 0, '200,170 200,60'))[0] && await quiet(mate), await stored(project, 0));

    await draw(page, 20, 60);
    await save(page);
    step('who had it before is asked then', await asks(page) === 1 && await stored(project, 0) === '200,170 200,60', await stored(project, 0));
    // Someone changes it again, with the question open.
    await put(project, 0, box(10, 10));
    await answer(page, 'Overwrite');
    step('"Overwrite" is only over what was asked about', await eventually(async () => await question(page).count() === 1 && /^Not saved/.test(await chip(page)))
        && await stored(project, 0) === '10,10', await stored(project, 0));

    const reads = '**/videos/*/annotations';
    await page.route(reads, (route) => route.abort('internetdisconnected'));
    await answer(page, 'Take theirs');
    await page.locator('.vf-note', { hasText: 'Could not read their save' }).waitFor();
    step('"Take theirs", which cannot be reached, leaves mine and the question', await question(page).count() === 1 && await boxes(page) === '20,170 20,60', await boxes(page));
    await page.unroute(reads);
    await answer(page, 'Take theirs');
    step('"Take theirs" shows theirs', await eventually(() => boxes(page), (all) => all === '10,10') === '10,10', await boxes(page));
    step('and nothing is left to save', await question(page).count() === 0 && (await state(page)).unsaved === 0 && !/^Not/.test(await chip(page)), await chip(page));
    await page.locator('#video-canvas').focus().catch(() => null);
    await press(page, 'Control+z');
    step('an undo brings none of mine back', await boxes(page) === '10,10', await boxes(page));
    await draw(page, 20, 60);
    await save(page);
    step('and an edit goes on from theirs', ...await has(project, 0, '10,10 20,60'));
    expected(from);
});

await session('moved, deleted, and undone', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Moved', { org });
    const { id: track_id } = await call(page, 'POST', `${at(project)}/tracks`, { label: 'box' });
    for (const frame of [0, 1, 2]) await put(project, frame, box(20, 170, { track_id }));
    await openVideo(page, project.name);
    await put(project, 0, box(80, 170, { track_id }));
    await put(project, 1);
    const [x, y] = await onPicture(page, 50, 185);
    await press(page, 'v');
    await page.mouse.click(x, y);
    await deleteSelected(page);
    await save(page);
    step('a box deleted here that they moved is asked about', await asks(page) === 1 && await stored(project, 0) === '80,170', await stored(project, 0));
    await answer(page, 'Take theirs');
    step('and is where they moved it', await eventually(() => boxes(page), (all) => all === '80,170') === '80,170', await boxes(page));

    await goTo(page, 1);
    // It is read again with the answer before: what was theirs is shown.
    step('a frame not edited shows theirs by then', await boxes(page) === '', await boxes(page));
    await goTo(page, 2);
    await press(page, 'v');
    await put(project, 2);
    await drag(page, [50, 185], [150, 185]);
    await page.mouse.up();
    await save(page);
    step('one moved here that they deleted as well', await asks(page) === 1 && await stored(project, 2) === '', await stored(project, 2));
    await answer(page, 'Overwrite');
    step('"Overwrite" keeps it', ...await has(project, 2, '120,170'));
    await press(page, 'Control+z');
    await save(page);
    step('and undone, it is where it was', (await has(project, 2, '20,170'))[0] && await quiet(page), `${await stored(project, 2)} ${await chip(page)}`);
    expected(from);
});

await session('several frames at once, and another video', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Several', { org });
    await openVideo(page, project.name);
    for (const frame of [0, 1, 2]) {
        await goTo(page, frame);
        await draw(page, 20, 170);
    }
    await put(project, 0, box(200, 60));
    await put(project, 2, box(200, 60));
    await save(page);
    await asks(page);
    step('the frame nobody else changed is stored', ...await has(project, 1, '20,170'));
    step('the others are asked about together', /2 frames, the first 0/.test(await question(page).innerText()), await question(page).innerText());
    await answer(page, 'Go to frame 0');
    step('and are led to', await eventually(async () => (await state(page)).index, (index) => index === 0) === 0 && await question(page).count() === 1);
    // One more edit after the question: it is no answer to it.
    await page.route('**/videos/*/annotations', async (route) => {
        await draw(page, 120, 60);
        await route.continue();
    }, { times: 1 });
    await answer(page, 'Take theirs');
    step('which the question is about then', /frame 0 of/.test(await question(page).innerText()), await question(page).innerText());
    step('one edited while theirs come stays asked about', await boxes(page) === '120,60 20,170' && await stored(project, 0) === '200,60', `${await boxes(page)} | ${await stored(project, 0)}`);
    await goTo(page, 2);
    step('the other is theirs', await boxes(page) === '200,60', await boxes(page));
    await page.locator('.video-item').first().click();
    await settled(page);
    step('opened again, the video still has mine', await boxes(page) === '120,60 20,170', await boxes(page));
    await asks(page);
    await answer(page, 'Overwrite');
    step('and stores it when told so', ...await has(project, 0, '120,60 20,170'));

    // Asked about one video while another one is open.
    const demo = { name: 'VideoDemo', id: 0 };
    await openVideo(page, demo.name);
    demo.id = (await state(page)).id;
    const [{ classes: [{ name: label }] }] = (await call(page, 'GET', '/projects/VideoDemo/schema')).tasks;
    for (const [what, theirs, wanted] of [['Take theirs', 200, '200,60'], ['Overwrite', 120, '200,60 20,60']]) {
        await draw(page, 20, 60);
        await call(page, 'PUT', `${at(demo)}/frames/0/annotations`, { annotations: [box(theirs, 60, { label })], draft: true });
        await page.locator('.video-item').nth(1).click();
        await asks(page);
        const other = (await state(page)).id;
        await answer(page, what);
        await page.locator('.video-item').nth(0).click();
        await settled(page);
        const [there, now] = [await boxes(page), await stored(demo, 0)];
        step(`"${what}" about a video that is not open`, other !== demo.id && there === wanted.split(' ').sort().join(' ') && now === there, `${other} | ${there} | ${now}`);
    }
    expected(from);
});

await session('nobody is asked about their own', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Own', { org });
    const doc = await call(page, 'GET', `/projects/${project.name}/schema`);
    delete doc.version;
    doc.tasks[0].classes[0].attributes = [{ key: 'pose', type: 'text', scope: 'frame' }];
    await call(page, 'PUT', `/projects/${project.name}/schema`, { document: doc });
    await openVideo(page, project.name);

    // A save under way while the next edit is made, and saved.
    const underWay = await hold(page, FRAMES, { times: 1 });
    await draw(page, 20, 170);
    await press(page, 'Control+s');
    await underWay.asked;
    await draw(page, 120, 170);
    await press(page, 'Control+s');
    await underWay.release();
    step('a save under way while the next edit is made', ...await has(project, 0, '120,170 20,170'));
    await eventually(() => quiet(page));

    // The server has it, and the answer is lost; twice, and an edit between.
    await page.route(FRAMES, lost, { times: 1 });
    await draw(page, 200, 170);
    await press(page, 'Control+s');
    await eventually(() => chip(page), (text) => /retry/.test(text));
    await draw(page, 200, 60);
    await press(page, 'Control+s');
    step('sent again after its answer was lost, with one edit more', (await has(project, 0, '120,170 20,170 200,170 200,60'))[0] && await eventually(() => quiet(page)),
        `${await stored(project, 0)} ${await chip(page)}`);
    await page.route(FRAMES, lost, { times: 1 });
    await press(page, 'Control+z');
    await press(page, 'Control+s');
    await eventually(() => chip(page), (text) => /retry/.test(text));
    await online(page);
    step('an undo whose answer is lost', (await has(project, 0, '120,170 20,170 200,170'))[0] && await eventually(() => quiet(page)), `${await stored(project, 0)} ${await chip(page)}`);
    // Theirs while the answer was lost is theirs all the same.
    await page.route(FRAMES, lost, { times: 1 });
    await draw(page, 20, 60);
    await press(page, 'Control+s');
    await eventually(() => chip(page), (text) => /retry/.test(text));
    await put(project, 0, box(10, 10));
    await online(page);
    step('but about theirs, that came in between', await asks(page) === 1 && await stored(project, 0) === '10,10', await stored(project, 0));
    await answer(page, 'Overwrite');
    await has(project, 0, '120,170 20,170 20,60 200,170');
    await eventually(() => quiet(page));
    expected(from);

    // Values of its frames, which the server writes on each.
    const none = problems.length;
    await press(page, 'v');
    await page.mouse.click(...await onPicture(page, 50, 185));
    const pose = page.locator('#video-object-panel').getByLabel(/pose/i).first();
    await pose.fill('sits');
    await pose.blur();
    const values = async () => Object.values(await call(page, 'GET', `${at(project)}/annotations`)).flatMap(({ annotations }) => annotations.map((a) => a.attributes?.pose ?? '-')).sort().join();
    await eventually(values, (all) => all === '-,-,-,sits');
    await draw(page, 120, 60);
    await save(page);
    step('an edit after a value was set', (await has(project, 0, '120,170 120,60 20,170 20,60 200,170'))[0] && await quiet(page), `${await stored(project, 0)} ${await chip(page)}`);
    step('and the value stays', await values() === '-,-,-,-,sits', await values());
    step('no save was refused for it', problems.length === none, problems.slice(none).join());
});

await session('what the assistant changed', async () => {
    const project = await videoProject(page, 'Assisted', { org });
    await openVideo(page, project.name);
    await draw(page, 20, 170);
    await save(page);
    await goTo(page, 1);
    await draw(page, 20, 60);
    // As its panel tells the page after each of its tools that writes.
    await put(project, 0, box(80, 170));
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('vf:annotations-changed', { detail: { tool: 'undo' } })));
    const on = (frame) => page.evaluate(async (n) => (await import('/dev/js/video.js')).editor.all[n].map(({ x }) => Math.round(x)).join(), frame);
    step('a frame not edited here shows it', await eventually(() => on(0), (all) => all === '80') === '80', await on(0));
    step('and one that is stays', await on(1) === '20', await on(1));
    await goTo(page, 0);
    await draw(page, 200, 170);
    await save(page);
    step('the next edits are from there on, and not asked about', (await has(project, 0, '200,170 80,170'))[0] && await stored(project, 1) === '20,60' && await quiet(page),
        `${await stored(project, 0)} ${await chip(page)}`);

    // Its proposals, on a frame edited here before the page has read it again.
    const from = problems.length;
    const { annotations: there } = (await call(page, 'GET', `${at(project)}/annotations`))[0];
    await put(project, 0, ...there.map(({ bbox, track_id }) => box(0, 0, { bbox, track_id })), box(20, 60, { confidence: 0.6, origin: 'agent:x' }));
    await draw(page, 120, 60);
    await save(page);
    step('where it is asked, the assistant is named', await asks(page) === 1 && /Not saved: the assistant changed frame 0 of/.test(await question(page).innerText()), await question(page).innerText().catch(String));
    expected(from);
});

await session('nor about an outline or a pose', async () => {
    const from = problems.length;
    const outlines = await videoProject(page, 'Outlines', { setup_type: 'Video Segmentation' });
    const [poses] = await call(page, 'GET', '/projects/VideoPose/videos');
    const outline = { type: 'polygon', label: 'box', points: [[10.25, 10.5], [60, 10], [60.125, 40]].map(([x, y]) => ({ x, y })) };
    const pose = { type: 'keypoints', label: 'person', keypoints: [[10, 10, 2], [60.5, 10, 1], [60, 40, 2], [10, 40, 0]] };
    for (const [project, shape, corners] of [[outlines, outline, [[120, 60], [200, 60], [200, 130], [120, 60]]],
        [{ name: 'VideoPose', id: poses.id }, pose, [[120, 60], [200, 60], [200, 130], [120, 130]]]]) {
        const answered = await call(page, 'PUT', `${at(project)}/frames/3/annotations`, { annotations: [shape, { ...shape, confidence: 0.62, origin: 'model:x' }], draft: true });
        await openVideo(page, project.name);
        await goTo(page, 3);
        const before = (await state(page)).boxes.length;
        await press(page, '1');
        if ((await page.evaluate(async () => (await import('/dev/js/video.js')).editor.className)) === null) await press(page, '1');
        for (const corner of corners) await page.mouse.click(...await onPicture(page, ...corner));
        await eventually(async () => (await state(page)).boxes.length === before + 1);
        let sent = 0;
        await page.route(FRAMES, async (route) => { sent += 1; await route.fetch(); await route.abort('internetdisconnected'); }, { times: 1 });
        await press(page, 'Control+s');
        await eventually(() => chip(page), (text) => /retry/.test(text));
        await online(page);
        const on = (await call(page, 'GET', `${at(project)}/annotations`))[3];
        step(`${shape.type}: sent again after its answer was lost`, sent === 1 && before === 2 && on.annotations.length === 2 && on.predictions.length === 1 && await quiet(page),
            told([answered, sent, before, on.annotations.length, on.predictions.length, await chip(page)]));
    }
    expected(from);
});

await session('proposals that come meanwhile', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Meanwhile', { org });
    const { id: track_id } = await call(page, 'POST', `${at(project)}/tracks`, { label: 'box' });
    await put(project, 0, box(20, 170, { track_id }));
    await put(project, 6, box(140, 170, { track_id }));
    await openVideo(page, project.name);
    await goTo(page, 3);
    await draw(page, 200, 60);
    const job = await call(mate, 'POST', `${at(project)}/tracking`, { method: 'interpolate', use_keyframes: true, start_frame: 0, end_frame: 6,
        annotations: [box(20, 170, { track_id, keyframe_frame: 0 }), box(140, 170, { track_id, keyframe_frame: 6 })] });
    await eventually(() => call(mate, 'GET', `/jobs/${job.id}`), ({ state: is }) => is === 'completed');
    const proposed = await stored(project, 3);
    await save(page);
    step('an edit of a frame that was filled in since is asked about', proposed !== '' && await asks(page) === 1 && await stored(project, 3) === proposed, `${proposed} | ${await stored(project, 3)}`);
    step('and tracking is said to have changed it', /Not saved: tracking changed frame 3 of/.test(await question(page).innerText()), await question(page).innerText());
    await answer(page, 'Take theirs');
    step('and shows the proposal then', await eventually(() => boxes(page), (all) => all === proposed) === proposed, await boxes(page));
    await draw(page, 200, 60);
    await save(page);
    step('to go on beside', ...await has(project, 3, [proposed, '200,60'].sort().join(' ')));
    expected(from);
});

await finish();
