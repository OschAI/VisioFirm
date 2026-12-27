/**
 * Shapes edited with the pointer: what a click picks, what a drag of a corner
 * or a turn leaves, what a copy is on another page, and an image that opens
 * only when asked again.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { BASE, call, chipSays, finish, login, openEditor, press, problems, session, step } from './keyboard-lib.mjs';
import { onPage, openShapes } from './shapes-lib.mjs';
import { eventually, hold, settled } from './waits.mjs';

const page = await login('pwuser');

const open = (...project) => openShapes(page, ...project);
const at = (x, y) => onPage(page, x, y);
const boxes = () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations
    .map(({ label, x, y, width, height, rotation }) => ({ label, x, y, width, height, rotation })));
const selected = () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.selected?.label ?? null);
const near = (a, b, by = 2) => Math.abs(a - b) <= by;

async function drag(from, to) {
    await page.mouse.move(...await at(...from));
    await page.mouse.down();
    await page.mouse.move(...await at(...to), { steps: 8 });
    await page.mouse.up();
}

const imageShown = (name) => eventually(() => page.locator('.image-info-text').innerText(), (text) => text.startsWith(name));
const notes = (text) => page.locator('.vf-note', { hasText: text });
const labels = async (name, image) => (await call(page, 'GET', `/projects/${name}/images/${image}/annotations`)).annotations.map((a) => a.label);

await session('a turned box', async () => {
    // Long and flat, turned by 30 degrees: its right end is lower than its left.
    await open('Turned', 'Oriented Bounding Box', [{ label: 'car', type: 'obbox', bbox: [300, 270, 300, 60], rotation: 30 }]);
    const along = (sign) => [450 + 100 * Math.cos(Math.PI / 6), 300 + sign * 100 * Math.sin(Math.PI / 6)];
    await page.click('#select-mode');
    await page.mouse.click(...await at(...along(1)));
    step('a click inside a turned box selects it', await selected() === 'car', String(await selected()));
    await page.mouse.click(...await at(...along(-1)));
    step('a click where it would be, turned the other way, does not', await selected() === null, String(await selected()));

    await page.mouse.click(...await at(450, 300));
    await page.evaluate(async () => {
        document.getElementById('rect-mode').click();
        const { editor: g } = await import('/dev/js/editor.js');
        g.select(g.annotations[0]);
    });
    const before = (await boxes())[0].rotation;
    await page.keyboard.down('Alt');
    await drag([450, 200], [600, 300]);
    await page.keyboard.up('Alt');
    const turned = (await boxes())[0].rotation;
    step('Alt and a drag turn the selected box', near(before, 30) && near(turned, 90), `${before} ${turned}`);
    step('which is an unsaved edit', !/^Saved/.test(await page.locator('#save-chip').innerText()), await page.locator('#save-chip').innerText());
    await press(page, 'Control+z');
    step('and is undone in one step', near((await boxes())[0].rotation, 30), String((await boxes())[0].rotation));
    await press(page, 'Control+Shift+S');
    await chipSays(page, /^Saved/);
});

await session('a click with the rectangle tool', async () => {
    await open('Clicked', 'Bounding Box', [{ label: 'van', bbox: [300, 300, 200, 100] }]);
    await page.click('#rect-mode');
    await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.select(null));
    await page.mouse.click(...await at(400, 350));
    step('it selects the box there', await selected() === 'van', String(await selected()));
    await page.mouse.click(...await at(100, 100));
    step('beside it nothing is drawn, and the box stays selected', (await boxes()).length === 1 && await selected() === 'van', String(await selected()));
    await drag([350, 330], [450, 370]);
    step('a drag over it draws another', (await boxes()).length === 2, String((await boxes()).length));
    await press(page, 'Control+Shift+S');
    await chipSays(page, /^Saved/);
});

await session('a corner dragged past the opposite one', async () => {
    await open('Corner', 'Bounding Box', [{ label: 'car', bbox: [300, 300, 200, 100] }]);
    await page.click('#select-mode');
    await page.mouse.click(...await at(400, 350));
    await drag([500, 400], [200, 200]);
    const [{ x, y, width, height }] = await boxes();
    step('the box lies on the other side, from the corner that stayed', near(x, 200) && near(y, 200) && near(width, 100) && near(height, 100),
        JSON.stringify({ x, y, width, height }));
    await press(page, 'Control+Shift+S');
    await chipSays(page, /^Saved/);
});

await session('a box dragged flat', async () => {
    const name = await open('Flat', 'Bounding Box', [{ label: 'car', bbox: [300, 300, 200, 100] }]);
    await page.click('#select-mode');
    await page.mouse.click(...await at(400, 350));
    const flat = async (what, from, to) => {
        await drag(from, to);
        const [{ width, height }] = await boxes();
        step(`${what}: a side is left`, width >= 1 && height >= 1, `${width} ${height}`);
        await press(page, 'Control+Shift+S');
        const chip = await chipSays(page, /^Saved|not saved|failed/i);
        const [{ bbox }] = (await call(page, 'GET', `/projects/${name}/images/shot_1.png/annotations`)).annotations;
        step('and it is saved', /^Saved/.test(chip) && near(bbox[2], width, 0.01) && near(bbox[3], height, 0.01), `${chip} ${bbox}`);
        await press(page, 'Control+z');
    };
    await flat('the top edge past the bottom', [400, 300], [400, 450]);
    await flat('the bottom edge past the top', [400, 400], [400, 250]);
    await flat('the left edge past the right', [300, 350], [560, 350]);
    await flat('the right edge past the left', [500, 350], [250, 350]);
    // Whole steps of the grid put a corner right on a side.
    await page.click('#grid-btn');
    await flat('a corner onto the line of the opposite one', [500, 400], [450, 300]);
    await page.click('#grid-btn');
    await press(page, 'Control+Shift+S');
    await chipSays(page, /^Saved/);
});

await session('a small object, seen from near', async () => {
    const name = await open('Small', 'Bounding Box', []);
    await page.click('#rect-mode');
    await page.mouse.move(...await at(400, 350));
    for (let i = 0; i < 25; i++) await page.mouse.wheel(0, -100);
    await settled(page);
    const [x, y] = await at(400, 350);
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 1, y + 1);
    await page.mouse.up();
    step('a click that trembles draws nothing', (await boxes()).length === 0, JSON.stringify(await boxes()));
    await drag([400, 350], [402, 352]);
    await drag([410, 340], [412, 360]);
    await press(page, 'Control+Shift+S');
    await chipSays(page, /^Saved|not saved/i);
    const stored = (await call(page, 'GET', `/projects/${name}/images/shot_1.png/annotations`)).annotations.map(({ bbox }) => bbox.map(Math.round).join());
    step('a box of two pixels is drawn, and a pole two pixels wide', stored.join(';') === '400,350,2,2;410,340,2,20', stored.join(';'));
});

await session('a corner dragged to the rim of the picture', async () => {
    // Its right and bottom edges lie half a pixel from those of the picture.
    await open('Rim', 'Bounding Box', [{ label: 'car', bbox: [800, 500, 159.5, 139.5] }]);
    await page.click('#select-mode');
    await page.mouse.click(...await at(880, 570));
    await drag([800, 500], [975, 655]);
    const [{ x, y, width, height }] = await boxes();
    step('past the opposite one, the box stays in the picture', x + width <= 960 && y + height <= 640 && width >= 1 && height >= 1,
        JSON.stringify({ x, y, width, height }));
    await press(page, 'Control+Shift+S');
    await chipSays(page, /^Saved/);
});

await session('a copy on another page', async () => {
    const name = await open('Copied', 'Bounding Box', [{ label: 'car', bbox: [300, 300, 200, 100] }]);
    await page.click('#select-mode');
    await page.mouse.click(...await at(400, 350));
    await press(page, 'Control+c');
    // The browser writes it in its own time, and not at all once the page is left.
    await eventually(() => page.evaluate(() => navigator.clipboard.readText()), (text) => text.includes('"car"'));
    await openEditor(page, name);
    await press(page, 'Control+v');
    const [, pasted] = await eventually(boxes, (found) => found.length === 2);
    step('it is pasted as large as it was, beside the first', pasted?.x === 310 && pasted.y === 310 && pasted.width === 200 && pasted.height === 100,
        JSON.stringify(pasted));
    await press(page, 'Control+z');
});

await session('an image that opens when asked again', async () => {
    const from = problems.length;
    let refuse = true;
    // From the start: it is read ahead, beside the first.
    await page.route('**/projects/Again*/images/shot_2.png', (route) => (refuse ? route.abort() : route.continue()));
    await open('Again', 'Bounding Box', []);
    await press(page, 'ArrowRight');
    const note = page.locator('.vf-note, .vf-tray__item', { hasText: 'Could not open shot_2.png' }).first();
    await note.waitFor();
    refuse = false;
    await page.getByRole('button', { name: 'Retry' }).first().click();
    await eventually(() => page.locator('.image-info-text').innerText(), (text) => text.startsWith('shot_2.png'));
    step('Retry opens it', /^shot_2\.png/.test(await page.locator('.image-info-text').innerText()));
    const place = await eventually(() => page.locator('#image-position').innerText(), (text) => text === '2 / 2');
    step('and the strip follows it, as for any other image', place === '2 / 2'
        && await page.locator('#image-strip .is-current').count() === 1, place);
    problems.splice(from, problems.length, ...problems.slice(from).filter((text) => !/ERR_FAILED/.test(text)));
});

await session('a joint, dragged and then hidden', async () => {
    await open('Joint', 'keypoints', [{ label: 'car', keypoints: [[200, 200, 2], [400, 400, 2]] }]);
    await page.click('#select-mode');
    await drag([200, 200], [260, 240]);
    await page.locator('.ma-kp-row').first().locator('[data-v="1"]').click();
    const joint = await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations[0].keypoints[0]);
    step('it stays where it was dragged to', near(joint[0], 260) && near(joint[1], 240) && joint[2] === 1, joint.join());
    await press(page, 'Control+z');
    await press(page, 'Control+z');
});

await session('the Export button', async () => {
    await open('Export', 'Bounding Box', []);
    await page.click('#viewport-btn-annotation');
    await page.click('#export-btn');
    const said = page.locator('#export-scope');
    step('with nothing annotated it says that there is nothing to export', /^None of the \d+ images is annotated/.test(await eventually(() => said.innerText(), (text) => text.startsWith('None')))
        && await page.locator('#confirm-export').isDisabled());
    await page.locator('#export-unannotated').check();
    step('and exports them all the same when asked', / not annotated\./.test(await eventually(() => said.innerText(), (text) => text.startsWith('Exports'))));
    const confirm = page.locator('#confirm-export');
    await page.click('.tab-link[data-tab="split-tab"]');
    await confirm.click();
    step('without a format, it goes back to where one is picked', await page.locator('#format-tab').isVisible());
    await page.click('.tab-link[data-tab="format-tab"]');
    await page.locator('.format-card').first().click();
    await page.click('#next-export-button');
    step('there is no split until it is asked for', !(await page.locator('#enable-splitting').isChecked()) && await page.locator('#train-ratio-value').isHidden());
    await page.locator('#enable-splitting').click();
    await page.locator('#train-ratio-value').fill('50');
    step('shares that do not add up cannot be exported', await confirm.isDisabled());
    await page.locator('#enable-splitting').click();
    step('without a split there are none to add up', await confirm.isEnabled() && await page.locator('#ratio-error').isHidden());
    await page.locator('#enable-splitting').click();
    step('and with it again they are as they were', await confirm.isDisabled()
        && await page.locator('#train-ratio-value').inputValue() === '50');
    await page.keyboard.press('Escape');
});

await session('a 3D box pressed on its photograph', async () => {
    await open('Solid', '3D Bounding Box', [{ label: 'car', box3d: { cx: 0, cy: 0, cz: 6, length: 2, width: 2, height: 2, yaw: 0.4 } }]);
    await page.click('#select-mode');
    await drag([480, 320], [520, 340]);
    step('is selected', await selected() === 'car');
    const undo = await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.undoable);
    step('and not edited: only its handles move it', undo === false, String(undo));
    const undoable = () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.undoable);
    const handle = await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.boxHandles[0]);
    await page.mouse.click(...await at(handle.x, handle.y));
    step('nor is it by a click on a handle', await undoable() === false);
    await drag([handle.x, handle.y], [handle.x + 40, handle.y + 10]);
    step('dragging the handle is an edit', await undoable() === true);
    await press(page, 'Control+z');
    step('undone in one step', await undoable() === false);
});

await session('a project without classes', async () => {
    await open('Classless', 'box', [], []);
    await page.click('#rect-mode');
    await drag([200, 200], [400, 300]);
    const notes = page.locator('.vf-note, .vf-tray__item', { hasText: 'no classes yet' });
    await drag([200, 200], [400, 300]);
    step('says so, once, and draws nothing that could not be saved', await notes.count() === 1 && (await boxes()).length === 0,
        `${await notes.count()} notes, ${(await boxes()).length} shapes`);
});

await session('a shape half drawn on the image before', async () => {
    const name = await open('Halfway', 'box polygon', []);
    await page.click('#rect-mode');
    await page.mouse.move(...await at(200, 200));
    await page.mouse.down();
    await page.mouse.move(...await at(400, 300), { steps: 4 });
    await press(page, 'ArrowRight');
    await imageShown('shot_2.png');
    await page.mouse.move(...await at(450, 350));
    await page.mouse.up();
    step('a box dragged out is not put on the next image', (await boxes()).length === 0, JSON.stringify(await boxes()));
    step('a note says that it is gone', await notes('rectangle on shot_1.png was not finished').count() === 1);
    step('and how one is finished', await notes('let go of the button').count() === 1 && await notes('Enter does it').count() === 0);

    await page.locator('.task-chip[data-task="polygon"]').click();
    for (const point of [[200, 200], [400, 200], [400, 400]]) await page.mouse.click(...await at(...point));
    await press(page, 'ArrowLeft');
    await imageShown('shot_1.png');
    await page.keyboard.press('Escape');
    step('nor is a polygon', (await boxes()).length === 0, JSON.stringify(await boxes()));
    step('a note says so too', await notes('polygon on shot_2.png was not finished').count() === 1
        && await notes('Enter does it').count() === 1);
    step('nothing is stored on either', (await labels(name, 'shot_1.png')).length + (await labels(name, 'shot_2.png')).length === 0);
});

await session('a shape half drawn in the task before', async () => {
    const name = await open('Taskhalf', 'polygon box', []);
    const task = (key) => page.locator(`.task-chip[data-task="${key}"]`).click();
    await page.click('#polygon-mode');
    for (const point of [[200, 200], [400, 200], [400, 400]]) await page.mouse.click(...await at(...point));
    await task('box');
    await page.keyboard.press('Escape');
    step('a polygon is not finished in the next task', (await boxes()).length === 0, JSON.stringify(await boxes()));
    step('a note says that it is gone', await notes('polygon on shot_1.png was not finished').count() === 1);
    await page.mouse.move(...await at(200, 200));
    await page.mouse.down();
    await page.mouse.move(...await at(400, 300), { steps: 4 });
    await press(page, 'Alt+1');
    await page.mouse.move(...await at(450, 350));
    await page.mouse.up();
    step('nor is a box dragged out', (await boxes()).length === 0, JSON.stringify(await boxes()));
    step('a note says so too', await notes('rectangle on shot_1.png was not finished').count() === 1);
    step('nothing is stored', (await labels(name, 'shot_1.png')).length === 0);
});

await session('a brush stroke held to the next image', async () => {
    const name = await open('Stroke', 'Semantic Segmentation', []);
    await page.click('#brush-mode');
    await page.mouse.move(...await at(200, 200));
    await page.mouse.down();
    await page.mouse.move(...await at(400, 300), { steps: 4 });
    await press(page, 'ArrowRight');
    await imageShown('shot_2.png');
    await page.mouse.move(...await at(500, 350));
    await page.mouse.up();
    const first = await eventually(() => labels(name, 'shot_1.png'), (found) => found.length === 1);
    step('what was painted is stored on its image', first.join() === 'car', first.join());
    step('and nothing on the next', (await boxes()).length === 0 && (await labels(name, 'shot_2.png')).length === 0);
});

await session('one click, answered after another task is taken', async () => {
    await open('Oneclick', 'polygon box', []);
    await page.route(/\/segment\/prepare$/, (route) => route.fulfill({ json: {} }));
    const answer = await hold(page, /\/segment$/, (route) => route.fulfill({ json: { x: 150, y: 150, width: 80, height: 60, score: 0.9, backend: 'test',
        polygon: [[150, 150], [230, 150], [230, 210]], box3d: null, mask: null } }));
    await page.click('#magic-mode');
    await page.mouse.click(...await at(180, 170));
    await answer.asked;
    await page.locator('.task-chip[data-task="box"]').click();
    await page.locator('.class-tag-label', { hasText: 'van' }).click();
    await answer.release();
    const [found] = await eventually(() => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations
        .map(({ type, task, label }) => ({ type, task, label }))), (all) => all.length === 1);
    step('it is of the task, the type and the class of the click', found?.type === 'polygon' && found.task === 'polygon' && found.label === 'car',
        JSON.stringify(found));
    await press(page, 'Control+z');
    await settled(page);
});

await session('a paste of something else', async () => {
    await open('Strange', 'Bounding Box', []);
    const paste = async (text) => {
        await page.evaluate((value) => navigator.clipboard.writeText(value), text);
        await press(page, 'Control+v');
    };
    for (const text of ['hello', '{"type":"rect"}', '{"type":"rect","label":"car","rotation":0,"x":"a","y":1,"width":5,"height":5}',
        '{"type":"polygon","label":"car","rotation":0,"points":[null]}']) {
        await paste(text);
        const said = await eventually(() => notes('Nothing to paste').count(), (count) => count > 0);
        step(`${text.slice(0, 40)}: a note, and no shape`, said === 1 && (await boxes()).length === 0, `${said} notes, ${JSON.stringify(await boxes())}`);
        await page.evaluate(() => { for (const x of document.querySelectorAll('.vf-note__x')) x.click(); });
    }
    await paste('{"type":"rect","label":"car","rotation":0,"isPreannotation":false,"x":100,"y":100,"width":50,"height":40}');
    step('a shape without the size of its image is one', (await eventually(boxes, (found) => found.length === 1)).length === 1);
    await press(page, 'Control+z');
    step('undone', (await eventually(boxes, (found) => found.length === 0)).length === 0);
    const undoable = () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.undoable);
    for (const [what, text, reason] of [
        ['of a class not there', '{"type":"rect","label":"lorry","rotation":0,"isPreannotation":false,"x":100,"y":100,"width":50,"height":40}', 'has no class lorry'],
        ['of another task', '{"type":"polygon","label":"car","rotation":0,"isPreannotation":false,"points":[{"x":1,"y":1},{"x":90,"y":1},{"x":9,"y":90}]}', 'A polygon does not fit the task'],
        ['turned', '{"type":"obbox","label":"car","rotation":30,"isPreannotation":false,"x":100,"y":100,"width":50,"height":40}', 'A rotated box does not fit the task'],
    ]) {
        await paste(text);
        const said = await eventually(() => notes(reason).count(), (count) => count > 0);
        step(`a shape ${what}: a note says why it does not fit`, said === 1 && (await boxes()).length === 0 && !await undoable(),
            `${said} notes, ${JSON.stringify(await boxes())}`);
    }
});

await session('a box pasted where boxes turn', async () => {
    await open('Turns', 'Oriented Bounding Box', []);
    await page.evaluate((value) => navigator.clipboard.writeText(value),
        '{"type":"rect","label":"van","rotation":0,"isPreannotation":false,"x":100,"y":100,"width":50,"height":40}');
    await press(page, 'Control+v');
    const pasted = await eventually(() => page.evaluate(async () =>
        (await import('/dev/js/editor.js')).editor.annotations.map(({ type, label }) => `${type} ${label}`).join()), (found) => found !== '');
    step('is one that turns', pasted === 'obbox van', pasted);
    await press(page, 'Control+z');
});

await page.goto(`${BASE}/dashboard/`);
await finish();
