/**
 * What makes the editors easy to work in: nothing cut off or covered at 1024
 * px, a picture that stays put, a new object selected, a 3D box panel that
 * goes where it is put, and lists and menus that say how they are.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `mate`.
 */
import { BOXES, choose, cut, fresh, owner as page, project, shoot, videoProject, write } from './edges-lib.mjs';
import { BASE, call, chipSays, finish, openEditor, openVideo, press, problems, RUN, step } from './keyboard-lib.mjs';
import { frames, onPage } from './shapes-lib.mjs';
import { eventually, hold, settled } from './waits.mjs';

const read = (find) => page.evaluate(async (source) => {
    const { editor } = await import('/dev/js/editor.js');
    return new Function('g', `return (${source})(g)`)(editor);
}, find.toString());

async function drag(x, y, right, bottom) {
    const [from, to] = [await onPage(page, x, y), await onPage(page, right, bottom)];
    await page.mouse.move(...from);
    await page.mouse.down();
    await page.mouse.move(...to, { steps: 4 });
    await page.mouse.up();
}

const boxOf = (selector) => page.locator(selector).evaluate((element) => {
    const { left, top, width, height } = element.getBoundingClientRect();
    return [left, top, width, height].map(Math.round);
});
const small = () => page.setViewportSize({ width: 1024, height: 700 });

await fresh('nothing cut off at 1024 px', async () => {
    const whole = async (what, parts) => {
        const bad = await cut(page, parts);
        step(`${what}: whole, and nothing over it`, bad.length === 0, JSON.stringify(bad));
    };
    const suggested = BOXES.map((box) => ({ ...box, confidence: 0.9 }));
    for (const [name, setup, classes] of [['Boxes', 'Bounding Box', ['car', 'van']], ['Lifted', '3D Bounding Box', ['car', 'van']]]) {
        const made = await project(name, { setup_type: setup, classes });
        const predictions = name === 'Boxes' ? suggested
            : [{ label: 'car', confidence: 0.9, box3d: { cx: 0, cy: 0.5, cz: 6, length: 4, width: 1.8, height: 1.5, yaw: 0 } }];
        await call(page, 'PUT', `/projects/${made}/images/shot_1.png/predictions`, { predictions });
        await small();
        await openEditor(page, made);
        await page.locator('#accept-suggestion').waitFor();
        await whole(`${setup}: the header`, '.image-info > :not(.image-info__spacer)');
        await whole(`${setup}: the classes and Approve`, '.class-tag, #save-chip, #approve-btn');
        const [, , width, height] = await boxOf('#labeling-canvas');
        step(`${setup}: the picture has the most of the window`, width >= 500 && height >= 400, `${width}x${height}`);
    }
    for (const width of [1024, 1100, 1280, 1440]) {
        await page.setViewportSize({ width, height: 700 });
        await openEditor(page, `Boxes${RUN}`);
        await press(page, 'Space');
        const [right, tools] = await page.evaluate(async () => {
            const { editor: { viewport, canvas } } = await import('/dev/js/editor.js');
            return [canvas.getBoundingClientRect().left + viewport.x + 960 * viewport.zoom, document.querySelector('.canvas-controls').getBoundingClientRect().left];
        });
        step(`${width} px: the whole picture shows, and the tools are beside it`, right <= tools && tools - right < 200, `${right} ${tools}`);
        await page.locator('.ma-rail-btn[data-pane="comments"]').click();
        const issue = page.locator('#comment-kind button', { hasText: 'Issue' });
        await whole(`${width} px: the kinds of a comment, and its pin`, '#comment-kind button, #comment-pin');
        await issue.click({ timeout: 2000 }).catch(() => undefined);
        step(`${width} px: an issue can be begun with the mouse`, await page.locator('#comment-categories').isVisible());
        await whole(`${width} px: and has its categories`, '#comment-categories button, #comment-body, #comment-send');
        await issue.evaluate((button) => button.previousElementSibling.click());
    }
    await small();
    await openEditor(page, await project('Painted', { setup_type: 'Semantic Segmentation', classes: ['road', 'sky'] }));
    const [canvas, bar] = [await boxOf('#labeling-canvas'), await boxOf('#mask-bar')];
    step('the bar of a label map is under the picture, not over it', bar[1] >= canvas[1] + canvas[3], `${canvas} ${bar}`);
    await whole('the bar of a label map', '#mask-bar > *');

    await openVideo(page, await videoProject('SmallVideo', { setup_type: 'Video Detection', classes: ['car'] }));
    await whole('a video: its header', '.vv-title > *, .vv-actions > *');
    await whole('a video: its controls', '.vv-transport .vv-group > :not(label)');
    const time = page.locator('#current-time');
    step('the time of the frame can be read', /^00:00\.00/.test(await time.innerText()) && (await time.boundingBox()).width > 40, `${await time.innerText()} ${(await time.boundingBox()).width}`);
    const remove = page.getByRole('button', { name: 'Delete…' });
    step('one button deletes in the range', await remove.count() === 1);
    await remove.click({ timeout: 2000 }).catch(() => undefined);
    const choices = page.locator('.vv-range [role="menuitem"]');
    step('and names what', (await choices.allInnerTexts()).join() === 'Annotations in the range,Suggestions in the range', (await choices.allInnerTexts()).join());
    await whole('its choices', '.vv-range [role="menuitem"]');
    await press(page, 'Escape');
    const rows = await page.locator('.vv-transport .vv-group').evaluateAll((groups) =>
        new Set(groups.map((group) => { const r = group.getBoundingClientRect(); return Math.round((r.top + r.bottom) / 2); })).size);
    step('which are one row', rows === 1, `${rows} rows`);
    await page.setViewportSize({ width: 1440, height: 900 });
});

await fresh('a new object is selected', async () => {
    const name = await project('Drawn', { setup_type: 'Bounding Box', classes: ['car', 'van'] });
    await openEditor(page, name);
    const now = () => read((g) => `${g.annotations.map((a) => a.label)} | ${g.annotations.indexOf(g.selected)}`);
    const is = async (what, wanted) => step(what, await eventually(now, (text) => text === wanted) === wanted, await now());
    await press(page, '1');
    await drag(100, 100, 220, 200);
    await is('a box is selected as it is drawn', 'car | 0');
    await press(page, '2');
    await is('a class picked next is for the next one, and lets go of it', 'car | -1');
    await drag(400, 100, 520, 200);
    await is('which is drawn with it', 'car,van | 1');
    await choose(page, 0);
    await press(page, '2');
    await is('an object that was picked takes the class', 'van,van | 0');

    await press(page, 'Control+s');
    await chipSays(page);
    await openVideo(page, await videoProject('DrawnVideo', { setup_type: 'Video Detection', classes: ['car', 'van'] }));
    await page.locator('.class-tag-label', { hasText: 'car' }).click();
    await page.locator('#rect-mode').click();
    const [left, top, width, height] = await boxOf('.vv-stage canvas');
    await page.mouse.move(left + width * 0.4, top + height * 0.4);
    await page.mouse.down();
    await page.mouse.move(left + width * 0.55, top + height * 0.6, { steps: 4 });
    await page.mouse.up();
    step('so is one of a video', await eventually(() => page.locator('#video-object-panel').isVisible()));
    await press(page, 'Control+s');
    const title = page.locator('#video-object-panel .ma-object__title');
    step('whose panel names its track once it is saved', (await eventually(() => title.innerText(), (text) => /track/.test(text))) !== null
        && /track/.test(await title.innerText()), await title.innerText());
    await chipSays(page);
});

await fresh('the picture stays put', async () => {
    const name = await project('Still', { setup_type: 'Bounding Box', classes: ['car', 'van', 'truck', 'bus', 'bicycle'] });
    await call(page, 'PATCH', '/me/preferences', { autosave: false });
    const moved = [];
    for (let width = 1024; width <= 1440; width += 52) {
        await page.setViewportSize({ width, height: 760 });
        await openEditor(page, name);
        const before = `${await boxOf('#labeling-canvas')}`;
        for (let i = 0; i < 11; i++) await drag(60 + i * 70, 60, 110 + i * 70, 120);
        await frames(page, 2);
        const after = `${await boxOf('#labeling-canvas')}`;
        if (after !== before) moved.push(`${width}: ${before} to ${after}, ${await page.locator('#save-chip').innerText()}`);
        await press(page, 'Control+s');
        await chipSays(page);
        await call(page, 'PUT', `/projects/${name}/images/shot_1.png/annotations`, { draft: true, annotations: [] });
    }
    step('while the unsaved edits are counted, at every width', moved.length === 0, moved.join('; '));
    await page.setViewportSize({ width: 1440, height: 900 });
});

await fresh('the 3D box panel', async () => {
    const open = async () => {
        await openEditor(page, 'Room3D');
        await page.locator('#view3d-panel').waitFor();
    };
    await open();
    const at = () => boxOf('#view3d-panel-head');
    const near = (a, b) => Math.abs(a[0] - b[0]) <= 2 && Math.abs(a[1] - b[1]) <= 2;
    const start = await at();
    step('without a box it has no empty numbers', !await page.locator('#box3d-length').isVisible());
    await page.mouse.move(start[0] + 30, start[1] + 14);
    await page.mouse.down();
    await page.mouse.move(start[0] - 170, start[1] + 114, { steps: 5 });
    await page.mouse.up();
    const put = [start[0] - 200, start[1] + 100];
    step('is dragged by its head', near(await at(), put), `${start} to ${await at()}`);
    await page.locator('#view3d-panel-head').focus();
    await press(page, 'ArrowRight', 'ArrowUp');
    const nudged = [put[0] + 16, put[1] - 16];
    step('or moved with the arrow keys', near(await at(), nudged), `${await at()}`);
    await page.locator('#view3d-panel-fold').click();
    step('folds down to its head', !await page.locator('#scene-info').isVisible() && await page.locator('#view3d-label').isVisible());
    await open();
    step('and is found again as it was left', near(await at(), nudged) && !await page.locator('#scene-info').isVisible(), `${await at()}`);
    await page.locator('#view3d-panel-fold').click();
    await page.setViewportSize({ width: 1024, height: 700 });
    await settled(page);
    const [scene, head] = [await boxOf('#view3d-stage'), await at()];
    step('in a smaller window it stays in the scene', head[0] >= scene[0] && head[0] + head[2] <= scene[0] + scene[2] && head[1] + head[3] <= scene[1] + scene[3],
        `${scene} ${head}`);
    await page.evaluate(() => localStorage.removeItem('visiofirm.box-panel'));
    await page.setViewportSize({ width: 1440, height: 900 });
});

await fresh('the 3D box panel in a small window', async () => {
    const crate = { label: 'crate', box3d: { cx: 1, cy: 0.5, cz: 0.25, length: 0.6, width: 0.4, height: 0.5, yaw: 0 } };
    await call(page, 'PUT', '/projects/Room3D/images/room0.ply/annotations', { draft: true, annotations: [crate] });
    const overMiddle = async () => {
        const [scene, panel] = [await boxOf('#view3d-stage'), await boxOf('#view3d-panel')];
        const [x, y] = [scene[0] + scene[2] / 2, scene[1] + scene[3] / 2];
        return panel[0] < x && panel[0] + panel[2] > x && panel[1] < y && panel[1] + panel[3] > y ? `${scene} ${panel}` : '';
    };
    const numbers = page.locator('#box3d-length');
    for (const [width, height, shown] of [[820, 700, false], [820, 900, false], [1024, 700, true]]) {
        await page.setViewportSize({ width, height });
        await openEditor(page, 'Room3D');
        await page.locator('#view3d-panel').waitFor();
        await choose(page, 0);
        await settled(page);
        const covered = await overMiddle();
        step(`it does not open over the middle of the scene, ${width}x${height}`, !covered, covered);
        step(`its numbers are ${shown ? 'there' : 'folded away'}, ${width}x${height}`, await numbers.isVisible() === shown);
        await shoot(page, `box-panel-${width}-${height}`);
    }
    await page.setViewportSize({ width: 820, height: 700 });
    await page.locator('#view3d-panel-fold').click();
    step('one click unfolds them', await numbers.isVisible());
    await openEditor(page, 'Room3D');
    await choose(page, 0);
    await settled(page);
    step('and it stays as it was left', await numbers.isVisible());
    await page.evaluate(() => localStorage.removeItem('visiofirm.box-panel'));
    await page.setViewportSize({ width: 1440, height: 900 });
});

const BUSY = { status: 503, json: { detail: 'The server is busy' } };

await fresh('lists and menus say how they are', async () => {
    const from = problems.length;
    const name = await project('Said', { setup_type: 'Bounding Box', classes: ['car', 'van'] });
    await write(name, 'shot_1.png', BOXES);
    const { version: _, ...document } = await call(page, 'GET', `/projects/${name}/schema`);
    await call(page, 'PUT', `/projects/${name}/schema`, { document: { ...document, fields: [{ key: 'note', type: 'text' }] } });
    await page.goto(`${BASE}/annotation/${name}`);
    await settled(page);
    const models = await hold(page, /\/api\/v1\/models$/, { answer: (route) => route.fulfill(BUSY), times: 1 });
    await page.click('#ai-preannotator-btn');
    await models.asked;
    const menu = () => page.locator('#dino-model').evaluate((select) => select.selectedOptions[0]?.text);
    step('the models are said to load', await menu() === 'Loading models…', await menu());
    await models.release();
    const reason = page.locator('#pa-run-reason');
    await reason.getByRole('button', { name: 'Retry' }).waitFor();
    step('and that they did not', await menu() === 'Could not load the models', await menu());
    await reason.getByRole('button', { name: 'Retry' }).click();
    step('Retry brings them', /DINO/.test(await eventually(menu, (text) => /DINO/.test(text ?? ''))), await menu());
    await press(page, 'Escape');

    const comments = await hold(page, /\/comments(\?|$)/, { answer: (route) => route.fulfill(BUSY), times: 1 });
    const answers = await hold(page, /\/response(\?|$)/, { answer: (route) => route.fulfill(BUSY), times: 1 });
    const saves = await hold(page, /\/history(\?|$)/, { answer: (route) => route.fulfill(BUSY), times: 1 });
    await page.locator('#viewport-btn-grid').click();
    await comments.asked;
    const list = page.locator('#comment-list');
    step('the comments are said to load', /Loading the comments/.test(await list.innerText()), await list.innerText());
    await comments.release();
    await page.locator('.ma-rail-btn[data-pane="comments"]').click();
    await list.getByRole('button', { name: 'Retry' }).click();
    step('and brought by Retry', await eventually(() => list.innerText(), (text) => /No open comments/.test(text)).then((text) => /No open comments/.test(text)));
    await page.locator('.ma-rail-btn[data-pane="history"]').click();
    await saves.asked;
    const pane = page.locator('#pane-history');
    step('the saves are said to load', /Loading the saves/.test(await pane.innerText()), await pane.innerText());
    await saves.release();
    await pane.getByRole('button', { name: 'Retry' }).click();
    step('and brought by Retry', await pane.locator('.ma-saves li').first().waitFor().then(() => true));

    await answers.asked;
    await page.locator('.ma-rail-btn[data-pane="fields"]').click();
    const fields = page.locator('#editor-fields');
    step('the fields are said to load', /Loading the fields/.test(await fields.innerText()), await fields.innerText());
    await answers.release();
    await fields.getByRole('button', { name: 'Retry' }).waitFor();
    const noted = page.locator('.vf-note', { hasText: 'Could not load the fields' });
    step('that they did not is said once, where they stand', await noted.count() === 0);
    await fields.getByRole('button', { name: 'Retry' }).click();
    step('and brought by Retry', await fields.getByLabel(/note/i).first().waitFor().then(() => true));

    await page.locator('.ma-rail-btn[data-pane="history"]').click();
    const again = await hold(page, /\/response(\?|$)/, { answer: (route) => route.fulfill(BUSY), times: 1 });
    await page.click('#next-image-btn');
    await again.asked;
    await again.release();
    await noted.getByRole('button', { name: 'Retry' }).click();
    await settled(page);
    await page.locator('.ma-rail-btn[data-pane="fields"]').click();
    step('or in a note while another pane is in view, whose Retry brings them', await fields.getByLabel(/note/i).first().waitFor().then(() => true));

    await page.fill('#class-search-input', 'zebra');
    step('a search that finds no class says so', await page.getByText('No class matches.').isVisible());
    problems.splice(from, problems.length, ...problems.slice(from).filter((text) => !/503|busy/.test(text)));
});

await fresh('no dark flash while the editor loads', async () => {
    const name = await project('Light', { setup_type: 'Bounding Box', classes: ['car'] });
    const script = await hold(page, /\/imageEditor[^/]*\.js$/, { times: 1 });
    const opening = page.goto(`${BASE}/annotation/${name}`);
    await script.asked;
    const cover = page.locator('#loading-overlay');
    await cover.waitFor();
    // Before the style sheet is there it has no colour at all, and the browser paints nothing.
    const colour = () => cover.evaluate((element) => getComputedStyle(element).backgroundColor.match(/[\d.]+/g).map(Number));
    const [red, green, blue] = await eventually(colour, ([,,, alpha = 1]) => alpha === 1);
    step('its cover has the colour of the page', Math.min(red, green, blue) > 200, [red, green, blue].join());
    step('and says what loads', /Loading project/.test(await cover.innerText()), await cover.innerText());
    await script.release();
    await opening;
    await cover.waitFor({ state: 'hidden' });
});

await fresh('model runs and passes say how they are', async () => {
    const from = problems.length;
    const name = await project('Passes', { setup_type: 'Bounding Box', classes: ['car', 'van'] });
    await call(page, 'PATCH', `/projects/${name}/settings`, { annotators: { blind: false } });
    const { id } = await call(page, 'POST', `/projects/${name}/images/shot_1.png/sets`, { start: 'blank' });
    await call(page, 'PUT', `/projects/${name}/sets/${id}/annotations`, { annotations: [], submit: true });
    await call(page, 'PUT', `/projects/${name}/images/shot_1.png/predictions`, { origin: 'model:mine-7', predictions: [{ label: 'car', bbox: [100, 100, 100, 80], confidence: 0.9 }] });
    const names = await hold(page, /\/runs(\?|$)/, { answer: (route) => route.fulfill(BUSY), times: 1 });
    await openEditor(page, name);
    await names.asked;
    await page.locator('#prediction-filter > button').first().click();
    const runs = page.locator('#pf-runs-section');
    step('the model runs are said to load', /Loading the model runs/.test(await runs.innerText()), await runs.innerText());
    await names.release();
    await runs.getByRole('button', { name: 'Retry' }).click();
    const named = () => page.locator('#pf-run').evaluate((select) => [...select.options].map(({ text }) => text).join());
    step('and named after Retry', /mine-7/.test(await eventually(named, (text) => /mine-7/.test(text)) ?? ''), await named());
    step('with nothing more to say', !/Loading|Could not/.test(await runs.innerText()), await runs.innerText());
    await press(page, 'Escape');

    const passes = await hold(page, /\/compare(\?|$)/, { times: 1 });
    await page.locator('#annotation-tabs .ma-tab', { hasText: 'Compare' }).click();
    await passes.asked;
    const panel = page.locator('#compare-panel');
    step('the comparison is said to load', /Loading the comparison/.test(await panel.innerText()), await panel.innerText());
    await passes.release();
    await panel.locator('.ma-compare__bar').waitFor();
    step('passes with nothing in them say so', /Nothing is annotated/.test(await panel.innerText()), await panel.innerText());
    await page.locator('#annotation-tabs .ma-tab', { hasText: 'Final' }).click();
    await panel.waitFor({ state: 'hidden' });
    await page.route(/\/compare(\?|$)/, (route) => route.fulfill(BUSY));
    await page.locator('#annotation-tabs .ma-tab', { hasText: 'Compare' }).click();
    step('a comparison that did not come is a note', await page.locator('.vf-note', { hasText: 'Could not open shot_1.png' }).waitFor().then(() => true));
    step('and leaves the tab as it was', await panel.isHidden());
    problems.splice(from, problems.length, ...problems.slice(from).filter((text) => !/503|busy/.test(text)));
});

await finish();
