/**
 * Approving an image, once: pressed twice, sent again after an answer that got
 * lost, from two tabs, and for an image left while it is being checked. And
 * the next task of a queue, asked for twice or overtaken.
 */
import { BASE, call, chip, chipSays, clearFocus, finish, login, problems, session, step } from './keyboard-lib.mjs';
import { sharedProject } from './late-lib.mjs';
import { eventually, hold, settled, visit } from './waits.mjs';

const shownName = (page) => page.locator('.image-info-text').textContent().then((text) => text.split(' ')[0]);
const api = (project) => `/projects/${encodeURIComponent(project)}`;
async function open(page, project, name) {
    await visit(page, `${BASE}/annotation/${encodeURIComponent(project)}`);
    await page.locator('#image-grid .vb-cell', { hasText: name }).click();
    await eventually(() => shownName(page), (shown) => shown === name);
}
/** The names whose final annotation is written, one for each request. */
function saves(page) {
    const names = [];
    page.on('request', (request) => {
        const name = request.method() === 'PUT' && /images\/([^/]+)\/annotations$/.exec(request.url())?.[1];
        if (name) names.push(name);
    });
    return names;
}
const thumbnail = (page, name) => page.locator(`#image-strip [data-tip="${name}"]`);
/** Submitted, and opened by a reviewer or not. */
const waits = (stage) => stage === 'submitted' || stage === 'in_review';
const saved = (page) => chipSays(page, /^Saved/);
const said = (page, text) => page.locator('.vf-note', { hasText: text }).count();

await session('approved twice', async () => {
    const page = await login('pwuser');
    const project = await sharedProject(page, 'Twice', ['a.png', 'b.png', 'c.png']);
    await call(page, 'PATCH', `${api(project)}/settings`, { workflow: { review: 'all', self_review: true } });
    const stage = async (name) => (await call(page, 'GET', `${api(project)}/images`)).find((image) => image.filename === name).stage;
    const button = page.locator('#approve-btn');

    await open(page, project, 'a.png');
    const sent = saves(page);
    const answer = await hold(page, '**/a.png/annotations');
    await page.keyboard.press('Control+Shift+S');
    await answer.asked;
    await page.keyboard.press('Control+Shift+S');
    await settled(page);
    await answer.release();
    await saved(page);
    await settled(page);
    step('a second press while the first is under way sends nothing', sent.length === 1, sent.join());
    step('and the image waits for its review', waits(await stage('a.png')), await stage('a.png'));
    // The button now says what it does: this is the review.
    await eventually(() => button.innerText(), (text) => text.startsWith('Approve'));
    await button.click();
    await eventually(() => stage('a.png'), (at) => at === 'done');
    step('once it says Accept, it accepts', await stage('a.png') === 'done' && sent.length === 2, `${await stage('a.png')} ${sent}`);
    await settled(page);
    await page.keyboard.press('Control+Shift+S');
    await settled(page);
    step('an image approved and not changed is not sent again', sent.length === 2, sent.join());

    // The server has it, and the page is told that it has not.
    await open(page, project, 'b.png');
    let lost = false;
    await page.route('**/b.png/annotations', async (route) => {
        if (route.request().method() !== 'PUT' || lost) return route.fallback();
        lost = true;
        await route.fetch();
        return route.fulfill({ status: 400, json: { detail: 'Lost' } });
    });
    await page.keyboard.press('Control+Shift+S');
    await page.locator('.vf-note', { hasText: 'Not saved' }).getByText('Retry', { exact: true }).click();
    await saved(page);
    step('Retry after an answer that got lost submits it, and accepts nothing', waits(await stage('b.png')), await stage('b.png'));

    const other = await page.context().newPage();
    for (const tab of [page, other]) await open(tab, project, 'c.png');
    await settled(page);
    for (const tab of [page, other]) {
        await tab.keyboard.press('Control+Shift+S');
        await saved(tab);
        await settled(page);
    }
    step('nor does the same image submitted from a second tab', waits(await stage('c.png')), await stage('c.png'));
    await other.close();
    problems.splice(0, problems.length, ...problems.filter((p) => !/400/.test(p)));
});

await session('left before it is approved', async () => {
    const page = await login('pwuser');
    const project = await sharedProject(page, 'Left', ['a.png', 'b.png']);
    const document = await call(page, 'GET', `${api(project)}/schema`);
    document.fields = [{ key: 'weather', type: 'text', required: true }];
    delete document.version;
    await call(page, 'PUT', `${api(project)}/schema`, { document });
    const answers = /\/response(:validate)?(\?|$)/;
    const next = async (key, name) => {
        await page.keyboard.press(key);
        await eventually(() => shownName(page), (shown) => shown === name);
    };

    await open(page, project, 'b.png');
    await page.locator('#editor-fields input').first().waitFor({ state: 'attached' });
    const sent = saves(page);
    let late = await hold(page, answers);
    await next('ArrowLeft', 'a.png');
    await late.asked;
    await page.keyboard.press('Control+Shift+S');
    await next('ArrowRight', 'b.png');
    await late.release();
    step('an image left while its fields load is said not to be approved', await said(page, 'a.png was not approved') === 1
        && await said(page, 'Another image was opened') === 1 && sent.length === 0, sent.join());
    step('and the empty field of the one in view is not held against it', await said(page, 'Fix the fields') === 0);

    // Another tab of the same image.
    await page.locator('.vf-note .vf-note__x').first().click();
    late = await hold(page, answers);
    await next('ArrowLeft', 'a.png');
    await late.asked;
    await page.keyboard.press('Control+Shift+S');
    await page.locator('#annotation-tabs .ma-tab', { hasText: 'My annotation' }).click();
    await eventually(() => page.locator('#annotation-tabs .is-active').innerText(), (text) => /My annotation/.test(text));
    await late.release();
    step('left for another tab, it does not speak of another image', await said(page, 'a.png was not approved') === 1
        && await said(page, 'Another tab was opened') === 1 && await said(page, 'Another image was opened') === 0);
    await page.locator('.vf-note .vf-note__x').first().click();
    await page.locator('#annotation-tabs .ma-tab', { hasText: 'Final' }).click();
    await eventually(() => page.locator('#annotation-tabs .is-active').innerText(), (text) => /Final/.test(text));
    await settled(page);

    // Approved; pressed again while the next one is on its way.
    const field = page.locator('#editor-fields input[type="text"]').first();
    await page.locator('.ma-rail-btn[data-pane="fields"]').click();
    await eventually(() => field.isEnabled());
    await field.fill('sunny');
    await clearFocus(page);
    await settled(page);
    await page.keyboard.press('Control+Shift+S');
    await eventually(() => sent.length);
    await saved(page);
    await settled(page);
    const opening = await hold(page, '**/b.png/annotations');
    const checks = await hold(page, answers);
    await page.keyboard.press('ArrowRight');
    await opening.asked;
    await page.keyboard.press('Control+Shift+S');
    await opening.release();
    await eventually(() => shownName(page), (shown) => shown === 'b.png');
    await checks.release();
    step('an approved image is not said to be unapproved', sent.join() === 'a.png' && await said(page, 'was not approved') === 0, sent.join());
});

await session('answers that are not stored', async () => {
    const page = await login('pwuser');
    const project = await sharedProject(page, 'Answers', ['a.png', 'b.png']);
    const document = await call(page, 'GET', `${api(project)}/schema`);
    document.fields = [{ key: 'weather', type: 'text' }];
    delete document.version;
    await call(page, 'PUT', `${api(project)}/schema`, { document });
    const at = (await call(page, 'GET', `${api(project)}/images`)).find((image) => image.filename === 'a.png').id;
    const stored = async () => (await call(page, 'GET', `${api(project)}/items/${at}/response?set=0`)).values?.weather;
    const field = page.locator('#editor-fields input[type="text"]').first();
    const next = async (key, name) => {
        await page.keyboard.press(key);
        await eventually(() => shownName(page), (shown) => shown === name);
        await eventually(() => field.isEnabled());
        await settled(page);
    };

    await open(page, project, 'a.png');
    await page.locator('.ma-rail-btn[data-pane="fields"]').click();
    await eventually(() => field.isEnabled());
    const answers = '**/response?**';
    await page.route(answers, (route) => (route.request().method() === 'PUT' ? route.fulfill({ status: 500, json: { detail: 'Broken' } }) : route.continue()));
    await field.fill('sunny');
    await clearFocus(page);
    step('the chip says so', /retry/.test(await chipSays(page, /retry/)), await chip(page));
    await next('ArrowRight', 'b.png');
    step('another image has its own', await field.inputValue() === '', await field.inputValue());
    await next('ArrowLeft', 'a.png');
    step('they are there when the image is opened again', await field.inputValue() === 'sunny', await field.inputValue());
    await page.keyboard.press('Control+Shift+S');
    await settled(page);
    await page.unroute(answers);
    step('and are sent again by themselves', await eventually(stored, (value) => value === 'sunny') === 'sunny', await stored());
    const approved = async () => (await call(page, 'GET', `${api(project)}/images`)).find((image) => image.filename === 'a.png').reviewed;
    step('and the approval that needs them', await eventually(approved) === true, String(await approved()));
    step('which the chip says', /^Saved/.test(await saved(page)), await chip(page));
    problems.splice(0, problems.length, ...problems.filter((p) => !/500/.test(p)));
});

await session('the next task of a queue', async () => {
    const page = await login('pwuser');
    const project = await sharedProject(page, 'Late', ['a.png', 'b.png', 'c.png', 'd.png']);
    const api = `/projects/${encodeURIComponent(project)}`;
    await visit(page, `${BASE}/annotation/${encodeURIComponent(project)}`);
    await page.locator('#image-grid .vb-cell', { hasText: 'a.png' }).click();
    await eventually(() => shownName(page), (name) => name === 'a.png');

    // Skipped with a reason; another image is opened, and a reason for it typed, before the answer.
    const skipped = await hold(page, '**/a.png/skip');
    await page.click('#skip-popover > button');
    await page.fill('#skip-reason', 'Blurred');
    await page.click('#skip-form button[type="submit"]');
    await skipped.asked;
    await thumbnail(page, 'b.png').click();
    await eventually(() => shownName(page), (name) => name === 'b.png');
    if (await page.locator('#skip-form').isHidden()) await page.click('#skip-popover > button');
    await page.fill('#skip-reason', 'Too dark');
    await skipped.release();
    step('a late answer leaves the reason typed for another image',
        await page.locator('#skip-form').isVisible() && await page.inputValue('#skip-reason') === 'Too dark', await page.inputValue('#skip-reason'));
    step('and the image it is typed for in view', await shownName(page) === 'b.png');

    await page.keyboard.press('Escape');
    if (await page.locator('#skip-form').isVisible()) await page.click('#skip-popover > button');

    // The next task is known, and its picture on its way: the image in view is still this one.
    const next = { image: await call(page, 'POST', `${api}/images/d.png/claim`), queue: { kind: 'annotate', remaining: 2, assigned: 0, submitted: 0, task_limit: null, limit_reached: false } };
    await page.route('**/queue/next*', (route) => route.fulfill({ json: next }));
    const opening = await hold(page, /\/images\/d\.png\/annotations/);
    await page.click('#next-task-btn');
    await opening.asked;
    const asked = [];
    await page.route('**/skip', (route) => { asked.push(decodeURIComponent(route.request().url())); return route.fulfill({ status: 503, json: { detail: 'Busy' } }); });
    await page.click('#skip-popover > button');
    await page.fill('#skip-reason', 'This one');
    await page.click('#skip-form button[type="submit"]');
    await eventually(() => asked.length);
    step('Skip is of the image in view, not of the one on its way', /\/b\.png\/skip$/.test(asked[0] ?? ''), asked.join());
    await opening.release();
    await eventually(() => shownName(page), (name) => name === 'd.png');
    step('the next task opens once it is here', await shownName(page) === 'd.png');

    // Asked for twice: what the first one claimed goes back to the others.
    await page.unroute('**/queue/next*');
    const claimed = [];
    for (const name of ['c.png', 'a.png']) claimed.push({ ...next, image: await call(page, 'POST', `${api}/images/${name}/claim`) });
    const freed = [];
    page.on('request', (request) => { if (/\/release$/.test(request.url())) freed.push(/images\/([^/]+)\/release$/.exec(request.url())[1]); });
    let arrive;
    const first = new Promise((done) => { arrive = done; });
    let nth = 0;
    await page.route('**/queue/next*', async (route) => {
        const json = claimed[nth++];
        if (nth === 1) await first;
        await route.fulfill({ json });
    });
    await page.click('#next-task-btn');
    await page.click('#next-task-btn');
    await eventually(() => shownName(page), (name) => name === 'a.png');
    arrive();
    await eventually(() => freed.includes('c.png'));
    step('a task overtaken by a later one is given back, the one in view is not',
        freed.includes('c.png') && !freed.includes('a.png') && await shownName(page) === 'a.png', freed.join());
    problems.splice(0, problems.length, ...problems.filter((p) => !/503|skip/.test(p)));
});

await finish();
