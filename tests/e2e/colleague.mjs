/**
 * Two people decide on the same suggestions, each in a browser of their own.
 * What the colleague accepted is an annotation of theirs: "Compare & merge"
 * takes it where it was left alone here, and asks where it was rejected,
 * moved or decided otherwise: what each has is there until the answer. No
 * save made after it takes it away, and one undo takes the whole merge back.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `mate`.
 */
import { choose, expected, fresh, mate, owner, project, videoProject } from './edges-lib.mjs';
import { call, chipSays, finish, openEditor, openVideo, press, problems, step } from './keyboard-lib.mjs';
import { onPage } from './shapes-lib.mjs';
import { drag } from './video-lib.mjs';
import { eventually, hold, settled } from './waits.mjs';

const IMAGE = 'shot_1.png';

async function suggested(name, setup, predictions, classes = ['car', 'van', 'bus', 'tram']) {
    const made = await project(name, { setup_type: setup, classes });
    const answer = await call(owner, 'PUT', `/projects/${made}/images/${IMAGE}/predictions`, { origin: 'model:x', replace: false, predictions });
    if (answer?.detail) throw new Error(JSON.stringify(answer));
    for (const page of [owner, mate]) await openEditor(page, made);
    return made;
}

/** The objects a page has: "car", or "car?" for a suggestion. */
const objects = (page = owner) => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations
    .map((a) => `${a.label}${a.isPreannotation ? '?' : ''}`).sort().join(' '));
const stored = async (name) => {
    const { annotations, predictions } = await call(owner, 'GET', `/projects/${name}/images/${IMAGE}/annotations`);
    return [...annotations.map(({ label }) => label), ...predictions.map(({ label }) => `${label}?`)].sort().join(' ');
};
const is = async (what, wanted, read = objects) => {
    const found = await eventually(read, (now) => now === wanted);
    step(what, found === wanted, String(found ?? await read()));
};
const note = (text) => owner.locator('.vf-note', { hasText: text });
const answer = async (text, name) => {
    await note(text).getByRole('button', { name, exact: true }).click();
    await settled(owner);
};
const save = async (page) => {
    await press(page, 'Control+s');
    await chipSays(page, /^(Draft s|S)aved/);
};
/** Save over what the colleague saved: refused, and asked about. */
const refusedSave = async () => {
    await press(owner, 'Control+s');
    await note('someone changed').waitFor();
};
/** Accept or delete one, by its class. */
const decide = async (page, label, ...keys) => {
    await choose(page, await page.evaluate(async (wanted) => (await import('/dev/js/editor.js')).editor.annotations
        .findIndex((a) => a.label === wanted), label));
    await press(page, ...keys);
};

/** What the server has of the first picture, a class and its place each. */
const placesOf = async (name) => {
    const { annotations, predictions } = await call(owner, 'GET', `/projects/${name}/images/${IMAGE}/annotations`);
    return [annotations, predictions].flatMap((all, i) => all.map(({ label, bbox }) => `${label}${i ? '?' : ''}@${Math.round(bbox?.[0] ?? 0)}`)).sort().join(' ');
};
const inView = (page = owner) => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations
    .map(({ label, x, isPreannotation }) => `${label}${isPreannotation ? '?' : ''}@${Math.round(x ?? 0)}`).sort().join(' '));
/** Move one across, as a drag of it does. */
const shift = async (page, label, by) => {
    await decide(page, label);
    await page.evaluate(async (across) => {
        const { editor: g } = await import('/dev/js/editor.js');
        g.pushToUndoStack();
        g.selected.x += across;
        g.annotationsChanged();
    }, by);
};
const turnPage = async (page, way) => {
    const before = await page.locator('.image-info-text').textContent();
    await page.click(`#${way}-image-btn`);
    await eventually(() => page.locator('.image-info-text').textContent(), (now) => now !== before);
    await settled(page);
};

const BOXES = ['car', 'van', 'bus', 'tram'].map((label, i) => ({ label, bbox: [100 + i * 200, 100, 100, 80], confidence: 0.9 }));

await fresh('boxes', async () => {
    const from = problems.length;
    const name = await suggested('BothBoxes', 'Bounding Box', BOXES);
    for (const label of ['van', 'bus', 'tram']) await decide(mate, label, 'y');
    await save(mate);
    await decide(owner, 'car', 'y');
    await decide(owner, 'van', 'n');
    await decide(owner, 'bus', 'Delete');
    await refusedSave();
    await is('what the colleague accepted is not saved over', 'bus car? tram van', () => stored(name));
    await answer('someone changed', 'Compare & merge');
    await is('merged, all of theirs are annotations', 'bus car tram van');
    const asked = note('decided differently');
    step('and it is asked about the two decided otherwise here', await asked.count() === 1 && /van/.test(await asked.innerText()) && /bus/.test(await asked.innerText())
        && !/tram/.test(await asked.innerText()), await asked.innerText().catch(() => 'nothing asked'));
    await press(owner, 'Control+z');
    await is('one undo takes the merge back', 'car tram?');
    step('and its question', await asked.count() === 0);
    await refusedSave();
    await is('a save is then refused as before', 'bus car? tram van', () => stored(name));
    await answer('someone changed', 'Compare & merge');
    await save(owner);
    await is('unanswered, the next save keeps them', 'bus car tram van', () => stored(name));
    await answer('decided differently', 'Keep mine');
    await is('"Keep mine" takes those two away, and no more', 'car tram');
    step('and says so', /van.*bus|bus.*van/.test(await note('Yours is kept').innerText()));
    await press(owner, 'Control+z');
    await is('which one undo takes back', 'bus car tram van');
    await press(owner, 'Control+y');
    await save(owner);
    await is('and a save stores', 'car tram', () => stored(name));
    expected(from, /412/);
});

await fresh('a suggestion a colleague moved, or rejected', async () => {
    const from = problems.length;
    const name = await suggested('BothMoved', 'Bounding Box', BOXES);
    await decide(mate, 'van', 'y');
    await shift(mate, 'van', 40);
    await decide(mate, 'bus', 'n');
    await save(mate);
    await decide(owner, 'car', 'y');
    await refusedSave();
    const theirs = await hold(owner, /\/images\/shot_1\.png\/annotations/, { method: 'GET', times: 1, answer: (route) => route.fulfill({ status: 503, json: { detail: 'Busy' } }) });
    await note('someone changed').getByRole('button', { name: 'Compare & merge' }).click();
    await theirs.asked;
    step('while their save is read, that is said', await note('Reading what they saved').waitFor({ timeout: 5000 }).then(() => true, () => false));
    step('and the question stays', await note('someone changed').count() === 1);
    await theirs.release();
    step('it did not come: that is said, and the question is there still', await note('Could not read their save').waitFor({ timeout: 5000 }).then(() => true, () => false)
        && await note('someone changed').count() === 1 && await note('Reading what they saved').count() === 0);
    await answer('someone changed', 'Compare & merge');
    step('merged, that is said, and the question is gone', await note('Their changes are in the image').count() === 1 && await note('someone changed').count() === 0);
    await is('left alone here, it is as they left it', 'car tram? van');
    step('and that one of theirs went is said', /1 object they deleted is gone here too/.test(await note('Their changes are in the image').innerText()));
    step('and nothing is asked', await note('decided differently').count() === 0);
    await save(owner);
    await is('nor is it undone by the next save', 'car tram? van', () => stored(name));
    expected(from, /412|503|Busy/);
});

await fresh('a suggestion moved or renamed here', async () => {
    const from = problems.length;
    const name = await suggested('BothChanged', 'Bounding Box', BOXES.slice(0, 3));
    await call(owner, 'PUT', `/projects/${name}/images/${IMAGE}/annotations`, { draft: true, annotations: [
        { label: 'tram', bbox: BOXES[3].bbox }, ...BOXES.slice(0, 3).map((box) => ({ ...box, origin: 'model:x' }))] });
    for (const page of [owner, mate]) await openEditor(page, name);
    const [places, there] = [inView, () => placesOf(name)];
    await is('as it is read', 'bus?@500 car?@100 tram@700 van?@300', places);
    await decide(mate, 'car', 'y');
    await decide(mate, 'van', 'y');
    await decide(mate, 'bus', 'n');
    await shift(mate, 'tram', 40);
    await save(mate);
    await shift(owner, 'car', 31);
    await shift(owner, 'bus', 31);
    await decide(owner, 'van', '4');
    const mine = 'bus?@531 car?@131 tram?@300 tram@700';
    await is('changed here, they are suggestions still', mine, places);
    await refusedSave();
    await answer('someone changed', 'Compare & merge');
    const both = 'bus?@531 car?@131 car@100 tram?@300 tram@740 van@300';
    await is('merged, what each has is there, and the annotation they moved once', both, places);
    const asked = note('decided differently');
    step('and all three are asked about', await asked.count() === 1 
        && /car, tram, van, bus/.test(await asked.innerText()), await asked.innerText().catch(() => 'nothing asked'));
    await save(owner);
    await is('unanswered, a save keeps both', both, there);
    await answer('decided differently', 'Keep mine');
    await is('"Keep mine" leaves mine', 'bus?@531 car?@131 tram?@300 tram@740', places);
    await press(owner, 'Control+z');
    await is('and is one undo', both, places);
    await press(owner, 'Control+z');
    await is('as the merge is: all is as it was before', mine, places);
    await press(owner, 'Control+y');
    await is('a redo merges as well', both, places);
    await answer('decided differently', 'Keep theirs');
    await is('"Keep theirs" leaves theirs', 'car@100 tram@740 van@300', places);
    await press(owner, 'Control+z', 'Control+z');
    await refusedSave();
    await answer('someone changed', 'Compare & merge');
    // What was saved from here is among what the server has.
    await is('and may be merged again, with nothing there twice', both, places);
    await save(owner);
    await is('and a save stores that', both, there);
    expected(from, /412/);
});

await fresh('answered once the picture was read again', async () => {
    const from = problems.length;
    const boxes = BOXES.slice(0, 2).map(({ label, bbox }) => ({ label, bbox }));
    for (const [side, where, wanted] of [['Keep mine', 'back in the picture', 'car@100 van@320'], ['Keep theirs', 'from the next picture', 'car@100 van@350']]) {
        const name = await project(side === 'Keep mine' ? 'AgainMine' : 'AgainTheirs', { setup_type: 'Bounding Box', classes: ['car', 'van', 'bus', 'tram'] });
        await call(owner, 'PUT', `/projects/${name}/images/${IMAGE}/annotations`, { annotations: boxes });
        for (const page of [owner, mate]) await openEditor(page, name);
        await shift(mate, 'van', 50);
        await save(mate);
        await shift(owner, 'van', 20);
        await refusedSave();
        await answer('someone changed', 'Compare & merge');
        await save(owner);
        await turnPage(owner, 'next');
        if (side === 'Keep mine') await turnPage(owner, 'prev');
        await answer('decided differently', side);
        await is(`"${side}" ${where} leaves that one`, wanted, inView);
        await save(owner);
        await is('and a save stores it', wanted, () => placesOf(name));
        await press(owner, 'Control+z');
        await is('it is one undo', 'car@100 van@320 van@350', inView);
        await press(owner, 'Control+y');
        await save(owner);
    }

    const name = await suggested('AgainClass', 'Classification', [{ label: 'van', confidence: 0.8 }]);
    await press(mate, 'y');
    await save(mate);
    await owner.locator('.class-tag-label', { hasText: 'car' }).click();
    await refusedSave();
    await answer('someone changed', 'Compare & merge');
    await save(owner);
    await turnPage(owner, 'next');
    await turnPage(owner, 'prev');
    await answer('decided differently', 'Keep mine');
    await is('a picture has one class still, one\'s own', 'car');
    await save(owner);
    await is('stored as well', 'car', () => stored(name));
    expected(from, /412/);
});

await fresh('an undo after they saved', async () => {
    const from = problems.length;
    const name = await project('Undone', { setup_type: 'Bounding Box', classes: ['car', 'van', 'bus', 'tram'] });
    await call(owner, 'PUT', `/projects/${name}/images/${IMAGE}/annotations`, { annotations: BOXES.slice(0, 2).map(({ label, bbox }) => ({ label, bbox })) });
    for (const page of [owner, mate]) await openEditor(page, name);
    await shift(owner, 'van', 20);
    await save(owner);
    await turnPage(owner, 'next');
    await turnPage(owner, 'prev');
    await press(owner, 'Control+z');
    await is('what was saved is undone, back in the picture', 'car@100 van@300', inView);
    await press(owner, 'Control+y');
    await save(owner);
    await turnPage(owner, 'next');
    await openEditor(mate, name);
    await shift(mate, 'car', 30);
    await save(mate);
    await turnPage(owner, 'prev');
    await is('theirs is there', 'car@130 van@320', inView);
    step('that there is no way back past it is said', await note('Undo starts anew').count() === 1);
    await press(owner, 'Control+z');
    await is('an undo does not take it away', 'car@130 van@320', inView);
    await press(owner, 'Control+s');
    await settled(owner);
    await is('nor does a save', 'car@130 van@320', () => placesOf(name));
    expected(from, /412/);
});

await fresh('the class of a picture', async () => {
    const from = problems.length;
    const name = await suggested('BothClass', 'Classification', [{ label: 'van', confidence: 0.8 }]);
    await press(mate, 'y');
    await save(mate);
    await owner.locator('.class-tag-label', { hasText: 'car' }).click();
    await refusedSave();
    await answer('someone changed', 'Compare & merge');
    await is('theirs is the one class of the picture', 'van');
    await save(owner);
    await is('and stays so in the next save', 'van', () => stored(name));
    await answer('decided differently', 'Keep mine');
    await is('"Keep mine" puts one\'s own in its place', 'car');
    await save(owner);
    await is('and a save stores it', 'car', () => stored(name));
    expected(from, /412/);
});

const mask = (x, y, across, down) => ({ size: [640, 960], counts: [x * 640 + y,
    ...Array.from({ length: across - 1 }, () => [down, 640 - down]).flat(), down, (960 - x - across) * 640 + 640 - y - down] });
const area = (label, x, y) => ({ label, mask: mask(x, y, 100, 80), bbox: [x, y, 100, 80] });
/** How many pixels of each class the server has. */
const pixels = (name) => async () => {
    const { annotations } = await call(owner, 'GET', `/projects/${name}/images/${IMAGE}/annotations`);
    return annotations.map(({ label, mask: { counts } }) => `${label} ${counts.filter((_, i) => i % 2).reduce((a, b) => a + b, 0)}`).sort().join(', ');
};
const fill = async (page, label, x, y) => {
    await page.locator('.class-tag-label', { hasText: label }).click();
    await press(page, 'f');
    await page.mouse.click(...await onPage(page, x, y));
};

await fresh('a label map', async () => {
    const from = problems.length;
    const name = await suggested('BothMasks', 'Semantic Segmentation', []);
    // What is painted already: one patch that each of them changes, elsewhere.
    await call(owner, 'PUT', `/projects/${name}/images/${IMAGE}/annotations`, { draft: true, annotations: [area('car', 100, 100), area('car', 400, 100)].slice(0, 1).concat(area('tram', 400, 100)) });
    await call(owner, 'PUT', `/projects/${name}/images/${IMAGE}/predictions`, { origin: 'model:x', replace: false,
        predictions: [{ ...area('van', 700, 400), confidence: 0.9 }, { ...area('bus', 100, 400), confidence: 0.8 }] });
    for (const page of [owner, mate]) await openEditor(page, name);
    for (const label of ['van', 'bus']) {
        await mate.locator('.class-tag-label', { hasText: label }).click();
        await mate.locator('#accept-suggestion').click();
    }
    // They make the painted car a van, too.
    await fill(mate, 'van', 150, 140);
    await save(mate);
    await owner.locator('.class-tag-label', { hasText: 'van' }).click();
    await owner.locator('#reject-suggestion').click();
    await fill(owner, 'bus', 450, 140);
    await note('someone changed').waitFor();
    const before = await pixels(name)();
    step('what the colleague accepted and painted is not saved over', before === 'bus 8000, tram 8000, van 16000', before);
    await answer('someone changed', 'Compare & merge');
    await is('merged, every pixel is of who changed it', 'bus van');
    await save(owner);
    await is('and so they are saved', 'bus 16000, van 16000', pixels(name));
    await answer('decided differently', 'Keep mine');
    await save(owner);
    await is('"Keep mine" takes away the pixels rejected here, and no more', 'bus 16000, van 8000', pixels(name));

    // Both paint the same ones: theirs, until one says otherwise.
    for (const page of [owner, mate]) await openEditor(page, name);
    await fill(mate, 'car', 150, 140);
    await save(mate);
    await fill(owner, 'tram', 150, 140);
    await note('someone changed').waitFor();
    await answer('someone changed', 'Compare & merge');
    await save(owner);
    await is('pixels both painted stay theirs', 'bus 16000, car 8000', pixels(name));
    await answer('decided differently', 'Keep mine');
    await save(owner);
    await is('until one\'s own are chosen', 'bus 16000, tram 8000', pixels(name));
    expected(from, /412/);
});

await fresh('a frame of a video', async () => {
    const from = problems.length;
    const name = await videoProject('BothVideo', { setup_type: 'Video Detection', classes: ['car', 'van', 'bus'] });
    const [{ id }] = await call(owner, 'GET', `/projects/${name}/videos`);
    const at = `/projects/${name}/videos/${id}`;
    const labels = ['car', 'van', 'bus'];
    const made = [];
    for (const [i, label] of labels.entries()) {
        const { id: track_id } = await call(owner, 'POST', `${at}/tracks`, { label });
        made.push({ type: 'rect', label, bbox: [20 + i * 100, 20, 60, 40], track_id, confidence: 0.9, origin: 'tracker:x' });
    }
    const put = await call(owner, 'PUT', `${at}/frames/0/annotations`, { annotations: made, draft: true });
    if (put?.detail) throw new Error(JSON.stringify(put));
    const onFrame = async () => {
        const { annotations, predictions } = (await call(owner, 'GET', `${at}/annotations`))['0'];
        return [...annotations.map(({ label }) => label), ...predictions.map(({ label }) => `${label}?`)].sort().join(' ');
    };
    const inPage = () => owner.evaluate(async () => (await import('/dev/js/video.js')).editor.annotations
        .map((a) => `${a.label}${a.isPreannotation ? '?' : ''}`).sort().join(' '));
    const pick = (page, label) => page.evaluate(async (wanted) => {
        const { editor } = await import('/dev/js/video.js');
        editor.select(editor.annotations.find((a) => a.label === wanted));
    }, label);
    for (const page of [owner, mate]) await openVideo(page, name);
    for (const label of ['van', 'bus']) {
        await pick(mate, label);
        await press(mate, 'k');
    }
    await save(mate);
    await pick(owner, 'car');
    await press(owner, 'k');
    await pick(owner, 'van');
    await press(owner, 'Delete');
    await refusedSave();
    await is('what the colleague accepted is not saved over', 'bus car? van', onFrame);
    await answer('someone changed', 'Compare & merge');
    await is('merged, theirs are annotations', 'bus car van', inPage);
    await press(owner, 'Control+z');
    await is('one undo takes the merge back', 'bus? car', inPage);
    await refusedSave();
    await is('and a save is refused as before', 'bus car? van', onFrame);
    await answer('someone changed', 'Compare & merge');
    await save(owner);
    await is('unanswered, the next save keeps them', 'bus car van', onFrame);
    await answer('decided differently', 'Keep mine');
    await is('"Keep mine" takes away the one deleted here', 'bus car', inPage);
    await save(owner);
    await is('and a save stores that', 'bus car', onFrame);

    // A track moved on both sides: it is on a frame once, but what each did is there.
    for (const page of [owner, mate]) await openVideo(page, name);
    const where = () => owner.evaluate(async () => (await import('/dev/js/video.js')).editor.annotations.map(({ label, x }) => `${label}@${Math.round(x)}`).sort().join(' '));
    for (const [page, by] of [[mate, 40], [owner, 15]]) {
        await pick(page, 'bus');
        await drag(page, [250, 40], [250 + by, 40]);
        await page.mouse.up();
        if (page === mate) await save(mate);
    }
    await refusedSave();
    await answer('someone changed', 'Compare & merge');
    await is('a track that both moved is there as each has it', 'bus@235 bus@260 car@20', where);
    await save(owner);
    await is('and a save keeps both', 'bus bus car', onFrame);
    await answer('decided differently', 'Keep mine');
    await is('"Keep mine" leaves mine', 'bus@235 car@20', where);
    await save(owner);
    const { 0: { annotations: last } } = await call(owner, 'GET', `${at}/annotations`);
    step('on its own track', last.find(({ label }) => label === 'bus')?.track_id === made[2].track_id, JSON.stringify(last.map(({ label, track_id }) => [label, track_id])));
    expected(from, /412/);
});

await fresh('answered once the video was read again', async () => {
    const from = problems.length;
    const name = await videoProject('AgainVideo', { setup_type: 'Video Detection', classes: ['car', 'van', 'bus'] });
    const [{ id }] = await call(owner, 'GET', `/projects/${name}/videos`);
    const at = `/projects/${name}/videos/${id}`;
    const { id: track_id } = await call(owner, 'POST', `${at}/tracks`, { label: 'bus' });
    const places = () => owner.evaluate(async () => (await import('/dev/js/video.js')).editor.annotations.map(({ label, x }) => `${label}@${Math.round(x)}`).sort().join(' '));
    const onFrame = async () => (await call(owner, 'GET', `${at}/annotations`))['0'].annotations.map(({ label, bbox }) => `${label}@${Math.round(bbox[0])}`).sort().join(' ');
    for (const [side, wanted] of [['Keep mine', 'bus@235'], ['Keep theirs', 'bus@260']]) {
        await call(owner, 'PUT', `${at}/frames/0/annotations`, { annotations: [{ type: 'rect', label: 'bus', bbox: [220, 20, 60, 40], track_id }] });
        for (const page of [owner, mate]) await openVideo(page, name);
        for (const [page, by] of [[mate, 40], [owner, 15]]) {
            await page.evaluate(async () => {
                const { editor } = await import('/dev/js/video.js');
                editor.select(editor.annotations[0]);
            });
            await drag(page, [250, 40], [250 + by, 40]);
            await page.mouse.up();
            if (page === mate) await save(mate);
        }
        await refusedSave();
        await answer('someone changed', 'Compare & merge');
        await save(owner);
        await owner.locator('.video-item').first().click();
        await owner.locator('#loading-overlay').waitFor({ state: 'hidden' });
        await settled(owner);
        await is('the video read again has both', 'bus@235 bus@260', places);
        await answer('decided differently', side);
        await is(`"${side}" leaves that one`, wanted, places);
        await save(owner);
        await is('and the frame is saved with it', wanted, onFrame);
    }
    expected(from, /412/);
});

await finish();
