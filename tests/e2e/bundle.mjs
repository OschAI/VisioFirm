/**
 * The bundled files as they ship: what a visit asks for, what loads only when
 * it is needed, where an error is said to come from, and what a page does whose
 * files are gone because the server was upgraded, or cannot be reached.
 */
import { BASE, axe, call, finish, login, openEditor, problems, session, step } from './keyboard-lib.mjs';
import { eventually, settled, visit } from './waits.mjs';

const inDist = (url) => url.startsWith(`${BASE}/static/dist/`);

/** Every file of ours `page` gets while `run` goes on: its URL and its headers. */
async function filesOf(page, run) {
    const files = [];
    const note = (response) => { if (response.url().startsWith(`${BASE}/static/`)) files.push(response); };
    page.on('response', note);
    await run();
    page.off('response', note);
    return Promise.all(files.map(async (response) => ({
        url: response.url(), headers: await response.allHeaders(),
    })));
}

/** The files of the server after an upgrade, or of one that is out of reach: `refuse` says how each is answered. */
async function without(page, pattern, refuse) {
    await page.route(pattern, refuse);
    return () => page.unroute(pattern, refuse);
}
const gone = (route) => route.fulfill({ status: 404, contentType: 'application/json', body: '{"detail":"Not Found"}' });
const unreachable = (route) => route.abort('connectionrefused');
/** Forget the complaints of the browser about requests this test refused. */
const expected = () => { problems.splice(0, problems.length, ...problems.filter((p) => !/static\/dist|status of 404|ERR_CONNECTION_REFUSED|api\/v1\/health/.test(p))); };

const note = (page, title) => page.locator('.vf-note', { hasText: title });

async function drawBox(page) {
    await page.locator('#rect-mode').click();
    await page.locator('.class-tag-label').first().click();
    const canvas = await page.locator('.image-container canvas').first().boundingBox();
    await page.mouse.move(canvas.x + canvas.width * 0.4, canvas.y + canvas.height * 0.4);
    await page.mouse.down();
    await page.mouse.move(canvas.x + canvas.width * 0.5, canvas.y + canvas.height * 0.5, { steps: 5 });
    await page.mouse.up();
}

/** Start the page's first tour from its button in the header. */
async function askForTour(page) {
    await page.locator('#vf-tutorial > button').click();
    const first = page.locator('#vf-tutorial [role="menuitem"]').first();
    if (await first.count()) await first.click();
}

await session('what a visit asks for', async () => {
    const page = await login('pwuser');
    const url = `${BASE}/annotation/PlaywrightDemo`;
    const first = await filesOf(page, () => visit(page, url));
    const scripts = first.filter((file) => /\.(js|css)$/.test(file.url));
    step('scripts and styles come from the bundle only', scripts.length > 2 && scripts.every((file) => inDist(file.url)), scripts.map((f) => f.url).join(' '));
    step('they are kept for good', scripts.every((file) => /immutable/.test(file.headers['cache-control'])));
    step('they travel compressed', scripts.every((file) => file.headers['content-encoding'] === 'gzip'));
    step('no source map is asked for', !first.some((file) => file.url.endsWith('.map')));
    const later = await page.evaluate(() => performance.getEntriesByType('resource').map((r) => r.name).filter((name) => /\/(pointCloudView|charts|runner)[^/]*\.js$/.test(name)));
    step('nothing of the 3D view, the charts or the tours', later.length === 0, later.join());
    await visit(page, url);
    const again = await page.evaluate(() => performance.getEntriesByType('resource').filter((r) => r.name.includes('/static/dist/'))
        .map((r) => ({ name: r.name, bytes: r.transferSize })));
    const asked = again.filter((file) => file.bytes > 0);
    step('a second visit asks for none of them again', again.length > 2 && asked.length === 0, asked.map((f) => f.name).join(' '));

    const editor = await filesOf(page, async () => {
        await askForTour(page);
        await page.locator('.driver-popover').waitFor();
    });
    step('a tour brings its library with it', editor.some((file) => /\/dist\/runner-\w+\.js$/.test(file.url)));
    await page.keyboard.press('Escape');

    await visit(page, `${BASE}/dashboard/`);
    const charts = await filesOf(page, async () => {
        const card = page.locator('.project-card', { hasText: 'PlaywrightDemo' });
        await card.locator('[aria-haspopup]').first().click();
        await card.locator('[data-action="overview"]').click();
        await page.locator('#image-stats .main-svg').first().waitFor();
    });
    step('the charts bring theirs, when an overview opens', charts.some((file) => /\/dist\/charts-\w+\.js$/.test(file.url)));
});

await session('where an error comes from', async () => {
    const page = await login('pwuser');
    await visit(page, `${BASE}/annotation/PlaywrightDemo`);
    const filed = page.waitForResponse((response) => response.url().endsWith('/client-errors'));
    // A page that lost its editor: the click below fails in requireId(), called by the view switch.
    await page.evaluate(() => {
        document.getElementById('annotation-view').remove();
        document.getElementById('viewport-btn-grid').click();
    });
    const { incident } = await (await filed).json();
    const { latest } = await call(page, 'GET', `/admin/incidents/${incident}`);
    step('the incident names the source, its line and the function',
        /requireId \(\/static\/ts\/core\/dom\.ts:\d+:\d+\)/.test(latest.traceback) && /show\d* \(\/static\/ts\/editor\/openAndClose\.ts:\d+:\d+\)/.test(latest.traceback)
        && !latest.traceback.includes('/static/dist/'), latest.traceback);
    problems.splice(0, problems.length, ...problems.filter((p) => !/annotation-view/.test(p)));
});

await session('a page from before an upgrade', async () => {
    const page = await login('pwuser');
    await call(page, 'PATCH', '/me/preferences', { autosave: false });
    await openEditor(page, 'PlaywrightDemo');
    await drawBox(page);
    const chip = page.locator('#save-chip');
    await eventually(() => chip.getAttribute('class'), (value) => /dirty/.test(value));
    step('an edit is not saved yet', /dirty/.test(await chip.getAttribute('class')), await chip.getAttribute('class'));

    const restore = await without(page, '**/static/dist/*.js', gone);
    await askForTour(page);
    const told = note(page, 'VisioFirm was updated');
    await told.waitFor();
    await askForTour(page);
    await askForTour(page);
    await settled(page);
    step('a part that is gone says so, once, with a way on', await told.count() === 1 && await told.getByText('Reload', { exact: true }).isVisible());
    step('and the button that asked still works', await page.locator('#vf-tutorial > button').isEnabled());
    await axe(page, 'the note', '.vf-tray');
    expected();

    // Reload, with work not saved: the browser asks, and staying loses nothing.
    page.removeAllListeners('dialog');
    const asked = new Promise((done) => {
        page.once('dialog', (dialog) => void dialog.dismiss().then(() => done(dialog.type())));
    });
    await told.getByText('Reload', { exact: true }).click();
    step('reloading with unsaved work asks first', await asked === 'beforeunload');
    step('the edit is still there, and the note too', /dirty/.test(await chip.getAttribute('class')) && await told.isVisible());
    await page.locator('#save-btn').click();
    await eventually(() => chip.getAttribute('class'), (value) => !/dirty|saving/.test(value));
    step('it can still be saved', !/dirty|error/.test(await chip.getAttribute('class')), await chip.getAttribute('class'));

    await restore();
    await Promise.all([page.waitForEvent('load'), told.getByText('Reload', { exact: true }).click()]);
    await askForTour(page);
    await page.locator('.driver-popover').waitFor();
    step('the reloaded page has everything', true);
    await page.close();
});

await session('what the browser kept from before an upgrade', async () => {
    const page = await login('pwuser');
    const older = (pattern) => page.route(pattern, async (route) => {
        const answer = await route.fetch();
        await route.fulfill({ response: answer, headers: { ...answer.headers(), 'x-visiofirm-version': '1.0' } });
    });
    await older('**/scenes/*/data*');
    const open = async () => {
        await visit(page, `${BASE}/annotation/Room3D`);
        const [read] = await Promise.all([page.waitForResponse(/\/scenes\/[^/]+\/data/), page.locator('#image-grid .vb-cell').first().click()]);
        await read.finished();
        await settled(page);
    };
    await open();
    step('a scan it kept does not say that VisioFirm was updated', await note(page, 'VisioFirm was updated').count() === 0);
    await older('**/annotations');
    await open();
    await note(page, 'VisioFirm was updated').waitFor();
    step('an answer of now does', true);
    await page.close();
});

await session('a scene whose viewer is gone', async () => {
    const page = await login('pwuser');
    await visit(page, `${BASE}/annotation/Room3D`);
    const restore = await without(page, '**/static/dist/*.js', gone);
    await page.locator('#image-grid .vb-cell').first().click();
    await note(page, 'VisioFirm was updated').waitFor();
    step('the view says it did not open', /Could not open room0\.ply/.test(await page.locator('#scene-loader').innerText()));
    await restore();
    expected();
    await page.close();
});

await session('a connection that is lost', async () => {
    const page = await login('pwuser');
    await visit(page, `${BASE}/annotation/PlaywrightDemo`);
    const back = await Promise.all([without(page, '**/static/dist/*.js', unreachable), without(page, '**/api/v1/health', unreachable)]);
    await askForTour(page);
    const failed = note(page, 'Could not start the tour');
    await failed.waitFor();
    step('it is not taken for an upgrade', await note(page, 'VisioFirm was updated').count() === 0);
    for (const restore of back) await restore();
    await failed.getByText('Retry').click();
    await page.locator('.driver-popover').waitFor();
    step('Retry gets the part once the connection is back', true);
    expected();
    await page.close();
});

await session('a page that arrives without its script', async () => {
    const page = await login('pwuser');
    const restore = await without(page, '**/static/dist/imageEditor-*.js', gone);
    await visit(page, `${BASE}/annotation/PlaywrightDemo`);
    const banner = page.locator('#page-incomplete');
    await banner.waitFor();
    step('it says that it is not complete', /did not load completely/.test(await banner.innerText()));
    await axe(page, 'the banner', '#page-incomplete');
    await restore();
    expected();
    await Promise.all([page.waitForEvent('load'), banner.getByText('Reload').click()]);
    await page.locator('#image-grid .vb-cell').first().waitFor();
    step('Reload brings the whole page', await page.locator('#page-incomplete').count() === 0);
    await page.close();
});

await finish();
