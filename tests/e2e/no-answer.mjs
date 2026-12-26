/**
 * A server that takes a request of a save and says nothing: the save is given
 * up after a while, says so, and is made again, and nothing waits for it for good.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `outsider`.
 */
import { call, chip, finish, openVideo, press, problems, session, step } from './keyboard-lib.mjs';
import { openShapes } from './shapes-lib.mjs';
import { page, org, at, box, boxes, expected, has, put, draw } from './two-videos-lib.mjs';
import { onPicture, videoProject } from './video-lib.mjs';
import { eventually, hold, settled } from './waits.mjs';

// Its modules are those of /dev/js/, which video-lib.mjs looks into.

const FIELDS = [{ key: 'note', type: 'text' }];
const HALF_A_MINUTE = 31_000;
const TWO_MINUTES = 121_000;

/** The next such request is never answered, though the server may have done it by `asked`. */
const silent = (method, pattern, done = false) => hold(page, pattern, { method, times: 1, before: (route) => (done ? route.fetch() : undefined) });
const says = (wanted) => eventually(() => chip(page), (text) => wanted.test(text));
const retry = () => page.evaluate(() => window.dispatchEvent(new Event('online')));

/** Do this, whose request gets no answer: whether the chip says so after a while. */
async function unanswered(method, pattern, work, { after = HALF_A_MINUTE, done = false } = {}) {
    const { asked } = await silent(method, pattern, done);
    await work();
    await asked;
    const before = await chip(page);
    await page.clock.fastForward(after);
    const text = await says(/^No answer · will retry/);
    await page.unroute(pattern);
    return [/^Saving/.test(before) && /^No answer · will retry/.test(text), `${before} / ${text}`];
}

async function withFields(name, classes = {}) {
    const doc = await call(page, 'GET', `/projects/${name}/schema`);
    delete doc.version;
    Object.assign(doc.tasks[0].classes[0], classes);
    await call(page, 'PUT', `/projects/${name}/schema`, { document: { ...doc, fields: FIELDS } });
}
const saved = () => says(/^(Draft s|S)aved/);

await session('a video whose saves are not answered', async () => {
    const from = problems.length;
    const project = await videoProject(page, 'Silent', { org });
    await withFields(project.name, { attributes: [{ key: 'pose', type: 'text', scope: 'frame' }] });
    const { id: track_id } = await call(page, 'POST', `${at(project)}/tracks`, { label: 'box' });
    await put(project, 0, box(20, 170, { track_id }));
    await openVideo(page, project.name);
    await page.clock.install();

    const { asked } = await silent('PATCH', '**/tracks/*/attributes');
    await press(page, 'v');
    await page.mouse.click(...await onPicture(page, 50, 185));
    const pose = page.locator('#video-object-panel').getByLabel(/pose/i).first();
    await pose.fill('sits');
    await pose.blur();
    await asked;
    await draw(page, 120, 170);
    await press(page, 'Control+s');
    await says(/^Saving/);
    await page.clock.fastForward(HALF_A_MINUTE);
    step('a value: that the server does not answer is said',
        await page.locator('.vf-note', { hasText: 'has not answered for 30 seconds' }).first().waitFor().then(() => true, () => false));
    step('and the save that waited goes through', ...await has(project, 0, '120,170 20,170'));
    await saved();

    step('a frame', ...await unanswered('PUT', '**/frames/*/annotations', async () => {
        await draw(page, 200, 170);
        await press(page, 'Control+s');
    }, { done: true }));
    // It was stored: sent again it is refused, and looked up.
    step('what is looked up for it', ...await unanswered('GET', '**/videos/*/annotations', retry, { after: TWO_MINUTES }));
    await retry();
    step('then it is saved', ...await has(project, 0, '120,170 20,170 200,170'));
    await saved();
    step('the track of a new object', ...await unanswered('POST', '**/videos/*/tracks', async () => {
        await draw(page, 120, 60);
        await press(page, 'Control+s');
    }));
    await retry();
    step('which is saved too', ...await has(project, 0, '120,170 120,60 20,170 200,170'));
    step('and the page has them all', await boxes(page) === '120,170 120,60 20,170 200,170', await boxes(page));

    await saved();
    const note = page.locator('#video-fields-panel').getByLabel(/note/i).first();
    step('its fields', ...await unanswered('PUT', '**/response?**', async () => {
        await note.fill('mine');
        await note.blur();
    }));
    await retry();
    step('which are saved as well', /aved/.test(await saved()), await chip(page));
    expected(from);
});

await session('a picture whose saves are not answered', async () => {
    const from = problems.length;
    const name = await openShapes(page, 'SilentPicture', 'Bounding Box', [{ type: 'rect', label: 'car', bbox: [200, 150, 100, 80] }]);
    await withFields(name);
    await page.reload();
    await settled(page);
    await page.locator('.ma-rail-btn[data-pane="fields"]').click();
    const note = page.locator('#editor-fields').getByLabel(/note/i).first();
    await note.waitFor();
    await page.clock.install();
    step('its fields', ...await unanswered('PUT', '**/response?**', async () => {
        await note.fill('mine');
        await note.blur();
    }));
    await retry();
    step('which are saved then', /aved/.test(await saved()), await chip(page));
    step('its objects', ...await unanswered('PUT', '**/images/*/annotations', () => press(page, 'Control+Shift+S')));
    await retry();
    const image = () => call(page, 'GET', `/projects/${name}/images/shot_1.png/annotations`);
    step('which are approved then', (await eventually(image, (all) => all.reviewed)).reviewed);
    expected(from);
});

await finish();
