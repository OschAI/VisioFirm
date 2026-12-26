/**
 * The dashboard, the new-project page, analytics and runs while their requests
 * take their time, or fail: an answer for a dialog that was left does nothing
 * to the next one, a project is made once, and what fails is said, with a way
 * to try it again.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { BASE, RUN, call, finish, login, problems, session, step } from './keyboard-lib.mjs';
import { sharedProject } from './late-lib.mjs';
import { eventually, hold, settled, visit } from './waits.mjs';

const page = await login('pwuser');
const FAILED = { status: 500, contentType: 'application/json', body: '{"error":{"code":"internal_error","message":"Not now."}}' };
const forgive = (text) => problems.splice(0, problems.length, ...problems.filter((problem) => !problem.includes(text)));
const open = (path) => visit(page, `${BASE}${path}`);
const card = (project) => page.locator('.project-card', { hasText: project });
async function act(project, name) {
    await card(project).locator('.menu-btn').click();
    await card(project).getByRole('menuitem', { name }).click();
}
const [one, two] = [await sharedProject(page, 'LateOne', ['a.png']), await sharedProject(page, 'LateTwo', ['b.png'])];
/** A picture of its own, as a file to pick. */
async function picture(name) {
    const url = await page.evaluate(() => Object.assign(document.createElement('canvas'), { width: 64, height: 48 }).toDataURL());
    return { name, mimeType: 'image/png', buffer: Buffer.from(url.split(',')[1], 'base64') };
}
const zone = page.locator('#import-zone');
const ready = () => zone.locator('[data-label]', { hasText: /ready to import/ }).waitFor();
const importing = page.locator('#import-form button[type="submit"]');

await session('an import left while it runs', async () => {
    await open('/dashboard/');
    const discarded = [];
    page.on('request', (request) => { if (request.method() === 'DELETE' && /\/uploads\//.test(request.url())) discarded.push(request.url()); });
    await act(one, 'Import data');
    await zone.locator('input[data-files]').setInputFiles([await picture('late.png'), await picture('a.png')]);
    await ready();
    const answer = await hold(page, /\/imports$/);
    await importing.click();
    await answer.asked;
    await page.keyboard.press('Escape');
    await act(two, 'Import data');
    await zone.locator('input[data-files]').setInputFiles([await picture('other.png')]);
    await ready();
    await answer.release();
    step('its files are not thrown away under it', discarded.length === 0, String(discarded.length));
    step('the other project\'s import stays as it is', await importing.textContent() === 'Import' && /ready/.test(await zone.locator('[data-label]').textContent()));
    const note = page.locator('.vf-note', { hasText: 'Imported 1 image into' });
    step('and a note says what came of it', await eventually(() => note.count()) === 1);
    step('which is a warning, with the reason for the file that was not', await note.evaluate((element) => element.classList.contains('vf-note--warn'))
        && (await note.textContent()).includes('a.png: the project already has a file with this name'), await note.textContent());
    await page.keyboard.press('Escape');

    await act(one, 'Import data');
    await zone.locator('input[data-files]').setInputFiles([await picture('more.png'), await picture('a.png')]);
    await ready();
    await importing.click();
    await page.locator('#import-form button', { hasText: 'Done' }).waitFor();
    await page.evaluate(() => { document.body.dataset.before = ''; });
    await page.locator('#import-modal .close-btn').click();
    step('left with Close, the cards count the new files too', await eventually(() => page.locator('body:not([data-before]) .project-card').count().catch(() => 0)) > 0);
    await settled(page);
});

await session('an import tried again from its note', async () => {
    const images = async (project) => (await call(page, 'GET', `/projects/${encodeURIComponent(project)}/images`)).map((image) => image.filename).sort().join();
    const label = () => zone.locator('[data-label]').textContent();
    const failed = page.locator('.vf-note', { hasText: `Import into ${one} failed` });
    await open('/dashboard/');
    await act(one, 'Import data');
    await zone.locator('input[data-files]').setInputFiles([await picture('of-one.png')]);
    await ready();
    const first = await hold(page, /\/imports$/, { answer: (route) => route.fulfill(FAILED), times: 1 });
    await importing.click();
    await first.asked;
    await page.keyboard.press('Escape');
    await act(two, 'Import data');
    await zone.locator('input[data-files]').setInputFiles([await picture('of-two.png'), await picture('of-two-too.png')]);
    await ready();
    await first.release();
    const again = await hold(page, /\/imports$/, { answer: (route) => route.fulfill(FAILED), times: 1 });
    await failed.getByRole('button', { name: 'Retry' }).click();
    await again.asked;
    await again.release();
    step('failed again, its files stay out of the other project\'s dialog', /^2 files ready/.test(await label()) && await importing.isEnabled(), await label());
    step('and it is told of again', await eventually(() => failed.count(), (count) => count === 1) === 1);
    if (await failed.count()) await failed.getByRole('button', { name: 'Retry' }).click();
    step('imported at last, a note says where', await eventually(() => page.locator('.vf-note', { hasText: `into ${one}` }).filter({ hasText: 'Imported 1 image' }).count()) === 1);
    step('and the other dialog is still open, with its files', await importing.isVisible() && /^2 files ready/.test(await label()));
    // Imported, the dashboard is read again.
    await Promise.all([page.waitForEvent('load'), importing.click()]);
    step('each project has its own', await images(two) === 'b.png,of-two-too.png,of-two.png' && (await images(one)).includes('of-one.png'), `${await images(one)} | ${await images(two)}`);
    forgive('500');
});

await session('an import that failed twice, left', async () => {
    await open('/dashboard/');
    await act(one, 'Import data');
    await zone.locator('input[data-files]').setInputFiles([await picture('given-up.png')]);
    await ready();
    const notes = page.locator('.vf-note', { hasText: 'Import failed' });
    await page.route(/\/imports$/, (route) => route.fulfill(FAILED));
    await importing.click();
    await notes.waitFor();
    await importing.click();
    await settled(page);
    await ready();
    step('there is one note of it', await eventually(() => notes.count(), (count) => count === 1) === 1, `${await notes.count()} notes`);
    await page.keyboard.press('Escape');
    step('and none once its files are given up', await notes.count() === 0, `${await notes.count()} notes`);
    await page.unroute(/\/imports$/);
    forgive('500');
});

await session('files that did not go up, then others', async () => {
    await open('/dashboard/');
    await act(one, 'Import data');
    const batches = /\/uploads\/[^/]+\/batch$/;
    await page.route(batches, (route) => route.fulfill(FAILED));
    await zone.locator('input[data-files]').setInputFiles([await picture('lost.png')]);
    const retry = zone.locator('[data-retry]');
    await retry.waitFor();
    await page.unroute(batches);
    await zone.locator('input[data-files]').setInputFiles([await picture('fine.png')]);
    await ready();
    step('those that failed can still be sent', await retry.isVisible());
    if (await retry.isVisible()) await retry.click();
    step('and join the others', await eventually(() => zone.locator('[data-label]').textContent(), (text) => /^2 files ready/.test(text)).then((text) => /^2 files/.test(text)));
    await page.keyboard.press('Escape');
    forgive('500');
});

await session('an upload cancelled for another', async () => {
    await open('/dashboard/');
    await act(one, 'Import data');
    const first = await hold(page, /\/uploads$/, { times: 1 });
    await zone.locator('input[data-files]').setInputFiles([await picture('first.png')]);
    await first.asked;
    await zone.locator('[data-cancel]').click();
    await zone.locator('input[data-files]').setInputFiles([await picture('second.png')]);
    await ready();
    await first.release();
    step('the one cancelled is not in the way of the other', /^1 file ready/.test(await zone.locator('[data-label]').textContent())
        && await zone.locator('[data-note]').textContent() === '' && await zone.locator('[data-retry]').isHidden(), await zone.locator('.vf-upload').innerText());
    await page.keyboard.press('Escape');
});

await session('classes added, the dialog left', async () => {
    await open('/dashboard/');
    await act(one, 'Add classes');
    await page.fill('#new-class-names', 'tram');
    const answer = await hold(page, /\/classes$/, { times: 1 });
    await page.click('#classes-form button[type="submit"]');
    await answer.asked;
    await page.keyboard.press('Escape');
    await act(two, 'Add classes');
    await page.fill('#new-class-names', 'bus');
    await answer.release();
    step('the dialog of the next project stays open', await page.locator('#classes-modal').isVisible() && await page.locator('#new-class-names').inputValue() === 'bus');
    step('and the class is in the project it was for', (await call(page, 'GET', `/projects/${encodeURIComponent(one)}/classes`)).includes('tram')
        && !(await call(page, 'GET', `/projects/${encodeURIComponent(two)}/classes`)).includes('tram'));
    await page.keyboard.press('Escape');
});

await session('classes typed while some are added', async () => {
    await open('/dashboard/');
    await act(one, 'Add classes');
    await page.fill('#new-class-names', 'ferry');
    let sent = 0;
    const answer = await hold(page, /\/classes$/);
    page.on('request', (request) => { if (request.method() === 'POST' && /\/classes$/.test(request.url())) sent++; });
    await page.click('#classes-form button[type="submit"]');
    await answer.asked;
    await page.fill('#new-class-names', 'ferry, barge');
    await page.press('#new-class-names', 'Enter');
    await answer.release();
    step('they are not sent before the first are in', sent === 1, String(sent));
    step('and the dialog stays, with what was typed', await page.locator('#classes-modal').isVisible() && await page.locator('#new-class-names').inputValue() === 'ferry, barge');
    await page.keyboard.press('Escape');
});

await session('a new project while its lists fail', async () => {
    const lists = [/\/templates$/, /\/annotation-types$/];
    for (const list of lists) await page.route(list, (route) => route.fulfill(FAILED));
    await open('/projects/new');
    await page.click('.np-row[data-type="Multi-task"]');
    const templates = page.locator('#template-rows');
    const tasks = page.locator('#task-rows');
    step('templates that cannot be read are told of', await eventually(() => templates.locator('.vf-flash-error').count()) === 1);
    step('and so are the types a task can have', await eventually(() => tasks.locator('.vf-flash-error').count()) === 1);
    for (const list of lists) await page.unroute(list);
    for (const list of [templates, tasks]) if (await list.locator('.vf-flash-error').count()) await list.getByRole('button', { name: 'Try again' }).click();
    step('trying again reads both', await eventually(() => templates.locator('.np-template').count()) > 0
        && await eventually(() => tasks.locator('.np-task').count()) === 2);
    forgive('500');
});

await session('a new project asked for twice', async () => {
    await open('/projects/new');
    await page.fill('#project-name', `Twice ${RUN}`);
    await page.fill('#class-names', 'dot');
    await page.locator('#create-zone input[data-files]').setInputFiles([await picture('dot.png')]);
    await page.locator('#create-btn:enabled').waitFor();
    let made = 0;
    const answer = await hold(page, /\/projects$/, { answer: (route) => { made++; return route.fulfill(FAILED); } });
    await page.click('#create-btn');
    await answer.asked;
    await page.locator('#project-name').evaluate((field) => field.dispatchEvent(new Event('input', { bubbles: true })));
    step('while it is made, it cannot be asked for again', await page.locator('#create-btn').isDisabled());
    await answer.release();
    step('and it can once that failed', await eventually(() => page.locator('#create-btn').isEnabled()) && made === 1, String(made));
    forgive('500');
});

await session('analytics and runs that cannot be read', async () => {
    const at = `/projects/${encodeURIComponent(one)}`;
    await page.route(/\/analytics\?/, (route) => route.fulfill(FAILED));
    await open(`${at}/analytics`);
    const again = page.locator('#an-feedback').getByRole('button', { name: 'Try again' });
    step('analytics offer to try again', await eventually(() => again.count()) === 1);
    await page.unroute(/\/analytics\?/);
    if (await again.count()) await again.click();
    step('and then show', await eventually(() => page.locator('#an-summary .an-kpi').count()) > 0);

    await page.route(/\/evaluations\?/, (route) => route.fulfill(FAILED));
    await open(`${at}/runs`);
    const note = page.locator('#evaluations-state', { hasText: 'Could not load the saved evaluations' });
    step('evaluations that cannot be read are told of by their name', await eventually(() => note.count()) === 1);
    await page.unroute(/\/evaluations\?/);
    await note.getByRole('button', { name: 'Retry' }).click();
    step('and are, tried again', await eventually(() => page.locator('#evaluations-state').innerText(), (text) => text === 'No evaluation saved yet.') === 'No evaluation saved yet.');
    forgive('500');
    forgive('Could not load');
});

await finish();
