/**
 * Answers that arrive after the person moved on: held back here on purpose,
 * they must not land on the project, the image or the section now in view.
 */
import { BASE, RUN, call, finish, login, problems, session, step } from './keyboard-lib.mjs';
import { depthOf, sharedProject } from './late-lib.mjs';
import { eventually, hold, settled, visit } from './waits.mjs';

async function overview(page, project) {
    const card = page.locator(`.project-card[data-project="${project}"]`);
    await card.locator('[aria-haspopup]').first().click();
    await card.locator('[data-action="overview"]').click();
}
const closeOverview = async (page) => {
    await page.keyboard.press('Escape');
    await page.locator('#overview-modal').waitFor({ state: 'hidden' });
};

await session('another project\'s overview', async () => {
    const page = await login('pwuser');
    await settled(page);
    // The charts' library is late, for a project with annotations; the next one, which no session opens, has none.
    const charts = await hold(page, /\/(charts-|plotly)[^/]*\.js$/);
    await overview(page, 'Signs');
    await page.locator('#overview-total', { hasText: 'images' }).waitFor();
    await closeOverview(page);
    await overview(page, 'PresetObb');
    const own = await eventually(() => page.locator('#overview-total').textContent(), (text) => /images/.test(text));
    await charts.release();
    await page.locator('#image-stats .main-svg').first().waitFor();
    step('a chart asked for by the project before is not drawn over this one\'s',
        /No annotations yet/.test(await page.locator('#annotations-per-image').innerText()),
        await page.locator('#annotations-per-image').innerText());
    await closeOverview(page);

    const statistics = await hold(page, '**/projects/Signs/statistics');
    await overview(page, 'Signs');
    await closeOverview(page);
    await overview(page, 'PresetObb');
    await statistics.release();
    step('nor are its numbers', await page.locator('#overview-total').textContent() === own, await page.locator('#overview-total').textContent());
});

await session('charts gone after an upgrade', async () => {
    const page = await login('pwuser');
    await page.route(/\/static\/dist\/.*\.js$/, (route) => route.fulfill({ status: 404, body: '' }));
    await overview(page, 'Signs');
    const told = page.locator('.vf-note', { hasText: 'VisioFirm was updated' });
    await told.waitFor();
    step('an overview whose charts are gone offers to reload the page, once',
        await told.count() === 1 && await told.getByText('Reload', { exact: true }).isVisible());
    problems.splice(0, problems.length, ...problems.filter((p) => !/static\/dist|status of 404/.test(p)));
});

// ------------------------------------------------------------ the 3D project

const switchTo = (page, view) => page.locator(`.view-switch-btn[data-view="${view}"]`);
const isOn = (page, view) => switchTo(page, view).evaluate((b) => b.classList.contains('active') && !b.disabled);
const shownName = (page) => page.locator('.image-info-text').textContent().then((text) => text.split(' ')[0]);
const thumbnail = (page, name) => page.locator(`#image-strip [data-tip="${name}"]`);
const picture = (page) => page.evaluate(() => document.querySelector('.image-container canvas').toDataURL());

async function openYard(page) {
    await visit(page, `${BASE}/annotation/Yard3D`);
    await page.locator('#image-grid .vb-cell', { hasText: 'yard0' }).click();
    await eventually(() => shownName(page), (name) => name === 'yard0.png');
}

await session('another image', async () => {
    const page = await login('pwuser');
    const estimated = await depthOf(page, []);
    await openYard(page);
    const late = await hold(page, /\/depth(\?|$)/);
    await switchTo(page, 'depth').click();
    await late.asked;
    await page.keyboard.press('ArrowRight');
    await eventually(() => shownName(page), (name) => name === 'yard1.png');
    await settled(page);
    const before = await picture(page);
    await late.release();
    step('the depth of the image before is not shown on this one', await picture(page) === before);
    step('an image without depth shows its photograph, and the switch says so', await isOn(page, 'image'));
    step('nothing is computed for it', !estimated.includes('yard1.png'), estimated.join());
    await page.keyboard.press('ArrowLeft');
    await eventually(() => isOn(page, 'depth').catch(() => false));
    step('the choice is kept for the next image that has one', await isOn(page, 'depth') && await shownName(page) === 'yard0.png');
});

await session('the view chosen stays', async () => {
    const page = await login('pwuser');
    await depthOf(page, ['yard0.png', 'yard1.png']);
    await openYard(page);
    const photograph = await picture(page);
    await switchTo(page, 'depth').click();
    await eventually(() => isOn(page, 'depth'));
    await settled(page);
    const depth = await picture(page);
    step('Depth shows another picture', depth !== photograph);
    await thumbnail(page, 'yard0.png').click();
    await settled(page);
    step('a click on the open image\'s own thumbnail keeps it', await isOn(page, 'depth') && await picture(page) === depth);

    await thumbnail(page, 'yard1.png').click();
    await eventually(() => shownName(page), (name) => name === 'yard1.png');
    await eventually(() => isOn(page, 'depth'));
    await settled(page);
    step('another image opens in Depth, by its thumbnail', await isOn(page, 'depth') && await picture(page) === depth);
    await switchTo(page, '3d').click();
    await eventually(() => isOn(page, '3d'));
    await page.keyboard.press('ArrowLeft');
    await eventually(() => shownName(page), (name) => name === 'yard0.png');
    await eventually(() => isOn(page, '3d'));
    step('and in 3D, by the keyboard', await isOn(page, '3d') && await page.locator('#view3d-stage').isVisible());
    await switchTo(page, 'image').click();
    await eventually(() => isOn(page, 'image'));
    await page.keyboard.press('ArrowRight');
    await eventually(() => shownName(page), (name) => name === 'yard1.png');
    await settled(page);
    step('and as a photograph again once that is chosen', await isOn(page, 'image') && await page.locator('#view3d-stage').isHidden());

    // Out of 3D, over the depth picture, to a photograph that does not come.
    for (const view of ['depth', '3d']) {
        await switchTo(page, view).click();
        await eventually(() => isOn(page, view));
    }
    await page.evaluate(() => {
        const { set, ...src } = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'src');
        // Its own address is in the browser's cache.
        Object.defineProperty(HTMLImageElement.prototype, 'src', { ...src, set(url) { set.call(this, /\/images\/yard1\.png$/.test(url) ? '/gone.png' : url); } });
    });
    await switchTo(page, 'image').click();
    await page.locator('.vf-note', { hasText: 'Could not switch view' }).waitFor();
    step('a photograph that does not load leaves the picture there is, and the switch says so',
        await isOn(page, 'depth') && await page.locator('#view3d-stage').isHidden());
    await switchTo(page, '3d').click();
    await eventually(() => isOn(page, '3d'));
    step('and 3D opens again', await isOn(page, '3d') && await page.locator('#view3d-stage').isVisible());
    problems.splice(0, problems.length, ...problems.filter((p) => !/404/.test(p)));
});

await session('the boxes of another image', async () => {
    const page = await login('pwuser');
    const box = (label, cx) => ({ type: 'box3d', label, box3d: { cx, cy: 0, cz: 6, length: 1, width: 1, height: 1, yaw: 0, pitch: 0, roll: 0 } });
    const path = (name) => `/projects/Yard3D/images/${name}/annotations`;
    const stored = async (name) => (await call(page, 'GET', path(name))).annotations.map((a) => `${a.label} ${a.box3d.cx}`).join();
    await call(page, 'PUT', path('yard0.png'), { annotations: [box('car', -2)] });
    await call(page, 'PUT', path('yard1.png'), { annotations: [box('forklift', 2)] });
    await depthOf(page, ['yard0.png', 'yard1.png']);
    await openYard(page);
    await switchTo(page, '3d').click();
    await eventually(() => isOn(page, '3d'));
    step('each image has its own box', await stored('yard0.png') === 'car -2' && await stored('yard1.png') === 'forklift 2',
        `${await stored('yard0.png')} | ${await stored('yard1.png')}`);

    const late = await hold(page, '**/pointcloud?*');
    await thumbnail(page, 'yard1.png').click();
    await eventually(() => shownName(page), (name) => name === 'yard1.png');
    // A page that left 3D is asked for it again.
    await switchTo(page, '3d').evaluate((button) => button.click());
    await late.asked;
    await settled(page);
    step('the 3D view waits for this image\'s points and boxes', await page.locator('#view3d-stage').isHidden());
    // The 3D box tool: a click on a cloud puts a box down.
    await page.locator('#box3d-mode').click();
    await page.locator('.class-tag-label').first().click();
    const view = await page.locator('.image-container').boundingBox();
    await page.mouse.click(view.x + view.width / 2, view.y + view.height / 2);
    await settled(page);
    await late.release();
    await eventually(() => isOn(page, '3d'));
    await thumbnail(page, 'yard0.png').click();
    await eventually(() => shownName(page), (name) => name === 'yard0.png');
    await settled(page);
    step('a click meanwhile leaves the image with its own box', await stored('yard1.png') === 'forklift 2', await stored('yard1.png'));
    step('and the image before with its own', await stored('yard0.png') === 'car -2', await stored('yard0.png'));
    for (const name of ['yard0.png', 'yard1.png']) await call(page, 'PUT', path(name), { annotations: [] });
});

// ------------------------------------------------------- comments and the queue

await session('a comment for another image', async () => {
    const page = await login('pwuser');
    await visit(page, `${BASE}/annotation/PlaywrightDemo`);
    await page.locator('#image-grid .vb-cell').first().click();
    const first = await eventually(() => shownName(page));
    const refuse = (route) => (route.request().method() === 'POST' ? route.fulfill({ status: 503, json: { detail: 'Busy' } }) : route.fallback());
    let posts = 0;
    page.on('request', (request) => { if (request.method() === 'POST' && /\/comments$/.test(request.url())) posts++; });
    const late = await hold(page, /\/images\/[^/]+\/comments$/, { answer: refuse });
    await page.locator('.ma-rail-btn[data-pane="comments"]').click();
    await page.locator('#comment-kind [data-kind="issue"]').click();
    await page.locator('#comment-categories [data-category="missing_object"]').click();
    const text = `Left on the first ${RUN}`;
    await page.fill('#comment-body', text);
    await page.locator('#comment-send').evaluate((button) => { button.click(); button.click(); });
    await late.asked;
    step('pressed twice, a comment is sent once', posts === 1, String(posts));
    await page.locator('#next-image-btn').click();
    const second = await eventually(() => shownName(page), (name) => name !== first);
    await late.release();
    problems.splice(0, problems.length, ...problems.filter((p) => !/503|comments/.test(p)));
    await page.locator('#comment-kind [data-kind="comment"]').click();
    await page.fill('#comment-body', 'Typed on the second');
    await page.locator('.vf-note', { hasText: 'not posted' }).getByText('Retry').first().click();
    await settled(page);
    const on = (name) => call(page, 'GET', `/projects/PlaywrightDemo/images/${name}/comments`).then((all) => all.filter((c) => c.body === text || c.body === 'Typed on the second'));
    const [mine, other] = [await on(first), await on(second)];
    step('Retry posts the comment that failed, on its own image', mine.length === 1 && mine[0].body === text && mine[0].category === 'missing_object', JSON.stringify(mine));
    step('and nothing on the image in view, whose comment is still being typed',
        other.length === 0 && await page.inputValue('#comment-body') === 'Typed on the second', JSON.stringify(other));
});

// ------------------------------------------------- the last item, still editable

await session('the fields of another image', async () => {
    const page = await login('pwuser');
    const project = await sharedProject(page, 'Fields', ['a.png', 'b.png']);
    const api = `/projects/${encodeURIComponent(project)}`;
    const schema = await call(page, 'GET', `${api}/schema`);
    schema.fields = [{ key: 'reviewed', type: 'bool', hotkey: 'shift+1' }];
    delete schema.version;
    await call(page, 'PUT', `${api}/schema`, { document: schema });
    await visit(page, `${BASE}/annotation/${encodeURIComponent(project)}`);
    await page.locator('#image-grid .vb-cell', { hasText: 'a.png' }).click();
    await page.locator('#editor-fields input').first().waitFor({ state: 'attached' });
    const saved = [];
    page.on('request', (request) => { if (request.method() === 'PUT' && /response/.test(request.url())) saved.push(request.url()); });
    const answers = await hold(page, /\/response(s)?(\/|\?|$)/);
    await page.keyboard.press('ArrowRight');
    await eventually(() => shownName(page), (name) => name === 'b.png');
    await answers.asked;
    await page.keyboard.press('Shift+1');
    await settled(page);
    await answers.release();
    step('a field set before this image\'s answers are here is not set on the image before', saved.length === 0, saved.join());
    await page.keyboard.press('Shift+1');
    await eventually(() => saved.length);
    step('and once they are here, it is set on this one', saved.length === 1, saved.join());

    // Back, and on again: the fields of a.png arrive while this image waits for the list, before its own are asked for.
    saved.length = 0;
    const before = await hold(page, /\/response(s)?(\/|\?|$)/);
    await page.keyboard.press('ArrowLeft');
    await eventually(() => shownName(page), (name) => name === 'a.png');
    await before.asked;
    const opening = await hold(page, '**/b.png/annotations');
    await page.keyboard.press('ArrowRight');
    await opening.asked;
    const listed = await hold(page, '**/images/page*');
    await page.evaluate(() => { window.dispatchEvent(new Event('vf:annotations-changed')); });
    await listed.asked;
    await opening.release();
    await eventually(() => shownName(page), (name) => name === 'b.png');
    await before.release();
    await page.keyboard.press('Shift+1');
    await settled(page);
    step('fields that arrive after their image was left take no answers', saved.length === 0, saved.join());
    await listed.release();
});

await session('the points of another scene', async () => {
    const page = await login('pwuser');
    const ready = async (name) => (await call(page, 'GET', `/projects/Room3D/scenes/${name}`)).ready;
    await eventually(async () => await ready('room0.ply') && await ready('room1.ply'));
    await visit(page, `${BASE}/annotation/Room3D`);
    await page.locator('#image-grid .vb-cell', { hasText: 'room0' }).click();
    const shown = () => page.locator('#view3d-stage').getAttribute('data-scene');
    await eventually(shown, (name) => name === 'room0.ply');
    await page.locator('.class-tag-label').first().click();
    const boxed = [];
    await page.route('**/scenes/*/click*', (route) => { boxed.push(route.request().url()); return route.fulfill({ status: 422, json: { detail: 'Nothing there' } }); });
    const view = await page.locator('#view3d-stage').boundingBox();
    const click = () => page.mouse.click(view.x + view.width / 2, view.y + view.height / 2);
    await click();
    await eventually(() => boxed.length);
    step('a click on the points asks for a box', boxed.length === 1, boxed.join());

    const next = await hold(page, /\/scenes\/room1\.ply$/);
    await page.keyboard.press('ArrowRight');
    await eventually(() => shownName(page), (name) => name === 'room1.ply');
    await next.asked;
    await settled(page);
    await click();
    await settled(page);
    step('the points of the scene before are gone, and take no click for this one', boxed.length === 1, boxed.join());
    await next.release();
    await eventually(shown, (name) => name === 'room1.ply');
    await click();
    await eventually(() => boxed.length === 2);
    step('its own do, once they are here', /room1/.test(boxed[1] ?? ''), boxed.join());
    problems.splice(0, problems.length, ...problems.filter((p) => !/422|click/.test(p)));
});

await session('the frames of another video', async () => {
    const page = await login('pwuser');
    await visit(page, `${BASE}/annotation/VideoDemo`);
    const video = (index) => page.locator('.video-item').nth(index);
    const ready = () => page.locator('#loading-overlay').waitFor({ state: 'hidden' });
    const canvas = page.locator('.vv-stage canvas').first();
    await page.locator('.class-tag-label').first().click();
    const draw = async (from) => {
        await page.click('#rect-mode');
        const at = await canvas.boundingBox();
        await page.mouse.move(at.x + at.width * from, at.y + at.height * 0.4);
        await page.mouse.down();
        await page.mouse.move(at.x + at.width * (from + 0.1), at.y + at.height * 0.6, { steps: 5 });
        await page.mouse.up();
        await page.click('#save-btn');
    };
    const id = Number(await video(1).getAttribute('data-video-id'));
    const stored = async () => Object.values(await call(page, 'GET', `/projects/VideoDemo/videos/${id}/annotations`))
        .flatMap((frame) => frame.annotations.map((a) => JSON.stringify(a.bbox ?? a)));
    await video(1).click();
    await settled(page);
    await ready();
    await draw(0.3);
    const own = await eventually(stored, (all) => all.length === 1);
    step('the second video has a box', own.length === 1, String(own.length));
    await video(0).click();
    await settled(page);
    await ready();
    await draw(0.4);
    await page.click('#select-mode');
    const at = await canvas.boundingBox();
    await page.mouse.click(at.x + at.width * 0.45, at.y + at.height * 0.5);
    await page.keyboard.press('ControlOrMeta+c');

    const frames = await hold(page, new RegExp(`/videos/${id}/annotations$`));
    await video(1).click();
    await frames.asked;
    await page.keyboard.press('ControlOrMeta+v');
    await settled(page);
    await frames.release();
    await ready();
    await page.click('#save-btn');
    await settled(page);
    const after = await stored();
    step('a paste before its frames are here does not replace what they hold', after.includes(own[0]), after.join(' '));
});

await session('another section of the console', async () => {
    const page = await login('pwuser');
    await visit(page, `${BASE}/admin/overview`);
    const users = await hold(page, '**/api/v1/admin/users**');
    await page.locator('a.adm-nav[data-section="users"]').click();
    await page.locator('a.adm-nav[data-section="audit"]').click();
    const title = page.locator('#admin-main h1').first();
    await eventually(() => title.textContent(), (text) => /Audit/.test(text));
    await users.release();
    step('a slow section does not replace the one opened after it', /Audit/.test(await title.textContent()), await title.textContent());
    step('and nothing says it is still loading', await page.locator('#admin-main').getAttribute('aria-busy') === null);
});

await session('incidents, answered late', async () => {
    const page = await login('pwuser');
    await visit(page, `${BASE}/admin/incidents`);
    const list = () => page.locator('.inc-tbl tbody tr[data-id]');
    await page.locator('.inc-detail h2').first().waitFor();

    // Searched for, and the focus moved on before the incident found has loaded.
    const found = await hold(page, /\/admin\/incidents\/[0-9a-f]+$/);
    await page.fill('.inc-search', 'e2e-save-0001');
    await found.asked;
    step('the search keeps the focus when its results are in', await page.locator('.inc-search').evaluate((e) => e === document.activeElement));
    const days = page.locator('input[name="retention_days"]');
    await days.focus();
    await found.release();
    step('an incident that loads late leaves the focus where it is', await days.evaluate((e) => e === document.activeElement),
        await page.evaluate(() => document.activeElement.className));
    await page.fill('.inc-search', '');
    await eventually(() => list().count(), (count) => count > 1);
    await page.locator('.inc-detail .inc-ref').first().waitFor();

    const twice = await hold(page, /\/admin\/incidents\/[0-9a-f]+$/);
    await page.evaluate(() => {
        window.draws = 0;
        new MutationObserver(() => { window.draws++; }).observe(document.querySelector('.inc-detail'), { childList: true });
    });
    // One that is not in view yet: the one in view is not read again.
    const other = await page.locator('.inc-tbl tr[data-id]:not(.is-sel)').first().getAttribute('data-id');
    const row = page.locator(`.inc-tbl tr[data-id="${other}"] .inc-title`);
    await row.click();
    await row.click();
    await twice.release();
    step('an incident clicked twice is drawn once', await page.evaluate(() => window.draws) === 1, String(await page.evaluate(() => window.draws)));
    await page.getByRole('button', { name: 'Copy as GitHub issue' }).click();
    await page.locator('.inc-detail .vf-flash-ok').waitFor();
    await row.click();
    await settled(page);
    step('and clicked once more, keeps the note under it', await page.locator('.inc-detail .vf-flash-ok').isVisible());
});

await session('organisations, listed late', async () => {
    const page = await login('pwuser');
    const [one, two] = [`One ${RUN}`, `Two ${RUN}`];
    await call(page, 'POST', '/orgs', { name: one });
    await visit(page, `${BASE}/settings/organisations`);
    // A logo changed while an organisation is made: the list asked for after the logo is read before that one is there, and arrives last.
    let lists = 0;
    let arrive;
    const older = new Promise((done) => { arrive = done; });
    let make;
    const made = new Promise((done) => { make = done; });
    await page.route('**/api/v1/orgs', async (route) => {
        if (route.request().method() === 'POST') {
            if (route.request().postDataJSON().name === two) await made;
            return route.continue();
        }
        if (++lists > 1) return route.continue();
        const response = await route.fetch();
        make();
        await older;
        return route.fulfill({ response });
    });
    await page.route(/\/orgs\/[^/]+\/logo$/, (route) => route.fulfill({ json: {} }));
    await page.fill('#create input', two);
    await page.click('#create button');
    await page.locator('.ws-logo input[type="file"]').first().setInputFiles({ name: 'logo.png', mimeType: 'image/png', buffer: Buffer.from('logo') });
    const card = (name) => page.locator('.ws-card', { hasText: name });
    await card(two).waitFor();
    arrive();
    await settled(page);
    step('an older list does not replace a newer one', await card(two).count() === 1 && await card(one).count() === 1);
    step('and the form below it is there once', await page.locator('.ws-create').count() === 1, String(await page.locator('.ws-create').count()));
});

await session('the classes card, while one is renamed', async () => {
    const page = await login('pwuser');
    const project = await sharedProject(page, 'Classes', ['a.png']);
    await visit(page, `${BASE}/projects/${encodeURIComponent(project)}/settings`);
    const row = (name) => page.locator(`#class-list li[data-class="${name}"]`);
    const list = await hold(page, /\/tasks\?/);
    await page.fill('#class-add input', 'tram');
    await page.click('#class-add button');
    await list.asked;
    await row('tram').waitFor();
    await row('tram').locator('input').fill('lorry');
    await list.release();
    step('a list that comes late leaves the name being typed', await row('tram').locator('input').inputValue() === 'lorry');
    await page.keyboard.press('Enter');
    await eventually(() => row('lorry').count());
    step('and the class is renamed', await row('lorry').count() === 1);
});

await finish();
