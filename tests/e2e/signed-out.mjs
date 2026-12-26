/**
 * A session that ends while a person works: the page says so, keeps what is
 * not saved, and goes on once the same person has signed in again. And two
 * people at one browser: a page made for one sends nothing as the other.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `mate`.
 */
import {
    BASE, browser, call, chip, chipSays, clearFocus, finish, openVideo, press, problems, refused, RUN, session, snap, axe, step, watch,
} from './keyboard-lib.mjs';
import { png } from './png.mjs';
import { onPage, openShapes } from './shapes-lib.mjs';
import { drag, openClip, videoProject } from './video-lib.mjs';
import { eventually, settled, visit } from './waits.mjs';

const BOX = { label: 'car', bbox: [120, 160, 160, 110] };
/** One white pixel. */
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGP4DwABAQEAG7buVgAAAABJRU5ErkJggg==', 'base64');
const ASKED = '.vf-dialog:modal:has-text("Sign in as pwuser")';

async function signIn(page, username, password = 'pw-secret') {
    await page.fill('input[name="identifier"]', username);
    await page.fill('input[name="password"]', password);
    await page.click('button[type="submit"]');
}

/** A browser of its own, as its cookie is taken away: signed in as pwuser. */
async function person() {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    watch(page, 'pwuser');
    await page.goto(`${BASE}/auth/login`);
    await signIn(page, 'pwuser');
    await page.waitForURL(/dashboard/);
    // The first save is the one asked for here, on a slow machine too.
    await call(page, 'PATCH', '/me/preferences', { autosave: false });
    return page;
}

/** The server no longer takes this browser for anybody, as after a session that ran out. */
const endSession = (page) => page.context().clearCookies();
/** What a page without a session is refused is what this is about. */
const forgive = () => problems.splice(0, problems.length, ...problems.filter((text) => !/ 401( |$)|status of 401/.test(text)));

/** Sign in in the tab that the dialog's link opens. */
async function signInThere(page, ...tries) {
    const [there] = await Promise.all([page.context().waitForEvent('page'), page.locator(`${ASKED} a`, { hasText: 'Sign in' }).click()]);
    await there.waitForLoadState();
    for (const [i, one] of tries.entries()) {
        await signIn(there, ...one);
        if (i < tries.length - 1) await there.waitForURL(/flash=error/);
    }
    return there;
}

const onServer = async (page, project, image = 'shot_1.png') =>
    (await call(page, 'GET', `/projects/${project}/images/${image}/annotations`)).annotations.map((a) => a.label);
const inPage = (page) => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.map((a) => a.label));

/** Draw a box, `down` pixels further down than the first. */
async function drawBox(page, down = 0) {
    await page.locator('#rect-mode').click();
    const [from, to] = [await onPage(page, 400, 60 + down), await onPage(page, 520, 160 + down)];
    await page.mouse.move(...from);
    await page.mouse.down();
    await page.mouse.move(...to, { steps: 4 });
    await page.mouse.up();
}

await session('a picture saved after the session ended', async () => {
    const page = await person();
    const project = await openShapes(page, 'Ended', 'Bounding Box', [BOX]);
    await drawBox(page);
    await endSession(page);
    await page.locator('#save-btn').click();
    await page.waitForSelector(ASKED);
    step('the page says that the session ended', true);
    step('and does not say that it is saved', !/^(Draft s|S)aved/.test(await chip(page)), await chip(page));
    await axe(page, 'signed out', '.vf-dialog');
    await snap(page, 'signed-out');
    // A wrong password first: the way back is kept.
    const there = await signInThere(page, ['pwuser', 'wrong'], ['pwuser']);
    await there.waitForURL(/signed-in/);
    await page.waitForSelector(ASKED, { state: 'detached' });
    step('the tab for signing in has no hold of the page, and says to go back', await there.evaluate(() => window.opener) === null
        && /You can close this tab/.test(await there.locator('body').innerText()), await there.locator('body').innerText());
    await chipSays(page);
    step('back again, the save went through by itself', (await onServer(page, project)).length === 2, await chip(page));
    forgive();
    await page.context().close();
});

await session('not now, and somebody else', async () => {
    const page = await person();
    const project = await openShapes(page, 'NotNow', 'Bounding Box', [BOX]);
    await drawBox(page);
    await endSession(page);
    await page.locator('#save-btn').click();
    await page.locator(`${ASKED} button`, { hasText: 'Not now' }).click();
    await eventually(() => chip(page), (text) => /Signed out/.test(text));
    step('put off, the chip says why nothing is saved', /Signed out · not saved/.test(await chip(page)), await chip(page));
    const note = page.locator('.vf-note', { hasText: 'You are signed out' });
    step('and a note stays', await eventually(() => note.count()) === 1);
    step('the work is still there', (await inPage(page)).length === 2);
    await drawBox(page, 200);
    step('and goes on', (await inPage(page)).length === 3);
    await settled(page);
    step('without being asked again', await page.locator(ASKED).count() === 0);

    await page.locator('#save-chip').click();
    await page.waitForSelector(ASKED);
    await signInThere(page, ['mate']);
    await page.waitForSelector(`${ASKED}:has-text("Another account is signed in")`);
    step('somebody else is not taken for the same person', true);
    step('and nothing is saved in their name', /Signed out/.test(await chip(page)), await chip(page));
    await signInThere(page, ['pwuser']);
    await page.waitForSelector(ASKED, { state: 'detached' });
    await settled(page);
    step('the note is gone with it', await note.count() === 0);
    await page.locator('#save-btn').click();
    await chipSays(page);
    step('back again, everything is saved', (await onServer(page, project)).length === 3, await chip(page));
    forgive();
    await page.context().close();
});

await session('another picture, and the grid', async () => {
    const page = await person();
    const project = await openShapes(page, 'Next', 'Bounding Box', [BOX], ['car'], 4);
    await visit(page, `${BASE}/annotation/${project}`);
    await page.locator('#viewport-btn-grid').focus();
    await press(page, 'Enter');
    await settled(page);
    await endSession(page);
    // Two on: the picture beside is here already.
    await clearFocus(page);
    await press(page, 'ArrowRight', 'ArrowRight');
    await page.waitForSelector(ASKED);
    await signInThere(page, ['pwuser']);
    await page.waitForSelector(ASKED, { state: 'detached' });
    const shown = await eventually(() => page.locator('.image-info-text').textContent(), (text) => text.startsWith('shot_3.png'));
    step('the picture asked for opens after signing in', shown.startsWith('shot_3.png'), shown);
    await settled(page);
    step('and no failure is left standing', await page.locator('.vf-note').count() === 0, (await page.locator('.vf-note').allTextContents()).join());
    forgive();
    await page.context().close();
});

await session('a video', async () => {
    const page = await person();
    const { name, id } = await openClip(page, 'EndedVideo');
    await page.locator('.class-tag-label').first().click();
    await page.locator('#rect-mode').click();
    await endSession(page);
    await drag(page, [40, 60], [140, 160]);
    await page.mouse.up();
    await page.locator('#save-btn').click();
    await page.waitForSelector(ASKED);
    await signInThere(page, ['pwuser']);
    await page.waitForSelector(ASKED, { state: 'detached' });
    await chipSays(page);
    const frames = await call(page, 'GET', `/projects/${name}/videos/${id}/annotations`);
    step('a box drawn on a video is saved after signing in', JSON.stringify(frames).includes('bbox'), await chip(page));
    forgive();
    await page.context().close();
});

await session('forms', async () => {
    const page = await person();
    await visit(page, `${BASE}/settings/account`);
    await page.fill('input[name="company"]', `Kept ${RUN}`);
    await endSession(page);
    await page.locator('button', { hasText: 'Save changes' }).click();
    await page.waitForSelector(ASKED);
    step('a form of the account asks before it is sent', await page.inputValue('input[name="company"]') === `Kept ${RUN}`);
    await signInThere(page, ['pwuser']);
    await page.getByText('Profile updated').first().waitFor();
    step('and is sent after signing in', (await call(page, 'GET', '/me')).company === `Kept ${RUN}`
        || await page.inputValue('input[name="company"]') === `Kept ${RUN}`);

    await visit(page, `${BASE}/projects/new`);
    await page.fill('#project-name', `Typed ${RUN}`);
    await page.fill('#class-names', 'car, van');
    await page.locator('#create-zone input[data-files]').setInputFiles([{ name: 'page.png', mimeType: 'image/png', buffer: PNG }]);
    await page.locator('#class-names').blur(); // looks at the files with these classes, which else opens the dialog under the click
    await page.locator('#annotation-summary p').waitFor();
    await page.locator('#create-btn:not(:disabled)').waitFor();
    await endSession(page);
    await page.locator('#create-btn').click();
    await page.waitForSelector(ASKED);
    await signInThere(page, ['pwuser']);
    const made = await eventually(() => call(page, 'GET', '/projects').catch(() => []), (projects) => JSON.stringify(projects).includes(`Typed ${RUN}`));
    step('a new project is made after signing in, as it was typed', JSON.stringify(made).includes(`Typed ${RUN}`));
    forgive();
    await page.context().close();
});

await session('found while typing', async () => {
    const page = await person();
    await visit(page, `${BASE}/projects/new`);
    const look = Promise.withResolvers();
    await page.route('**/uploads/*/annotations*', async (route) => { await look.promise; await route.continue(); });
    await page.fill('#project-name', `Asked once ${RUN}`);
    await page.locator('#create-zone input[data-files]').setInputFiles([{ name: 'page.png', mimeType: 'image/png', buffer: PNG }]);
    await page.waitForRequest(/uploads\/.*\/annotations/);
    await page.fill('#class-names', 'car, van');
    await endSession(page);
    look.resolve(); // the dialog takes the focus from the field, whose change is one more request
    await page.waitForSelector(ASKED);
    step('the page asks once', await page.locator('.vf-dialog:modal').count() === 1, String(await page.locator('.vf-dialog:modal').count()));
    await page.locator(ASKED).last().locator('a', { hasText: 'Sign in' }).evaluate((link) => { link.id = 'the-sign-in'; });
    const [there] = await Promise.all([page.context().waitForEvent('page'), page.locator('#the-sign-in').click()]);
    await there.waitForLoadState();
    await signIn(there, 'pwuser');
    const summary = await eventually(() => page.locator('#annotation-summary').innerText(), (text) => text.includes('No annotation files'), 8000);
    step('what waited is asked after signing in', summary.includes('No annotation files'), summary);
    step('and nothing asks any more', await page.locator('.vf-dialog:modal').count() === 0);
    forgive();
    await page.context().close();
});

await session('a page asked for', async () => {
    const page = await person();
    await endSession(page);
    await page.goto(`${BASE}/settings/preferences?a=1&b=2`);
    step('a page opened without a session leads to signing in', new URL(page.url()).pathname === '/auth/login', page.url());
    await signIn(page, 'pwuser', 'wrong');
    await page.waitForURL(/flash=error/);
    await signIn(page, 'pwuser');
    await page.waitForURL(/settings/);
    step('and back to it, also after a wrong password', page.url() === `${BASE}/settings/preferences?a=1&b=2`, page.url());
    refused.add('GET /projects/none/none.png');
    const picture = await page.request.get(`${BASE}/projects/none/none.png`, { headers: { cookie: '' } });
    step('a file is refused as before', picture.status() === 401 || picture.status() === 404, String(picture.status()));
    forgive();
    await page.context().close();
});

/** Somebody else signs in in another tab of the same browser, as after a colleague sat down at it. */
async function otherSignsIn(page) {
    const there = await page.context().newPage();
    await there.goto(`${BASE}/auth/logout`);
    await there.goto(`${BASE}/auth/login`);
    await signIn(there, 'mate');
    await there.waitForURL(/dashboard/);
    await page.bringToFront();
    return there;
}
/** What the page was about to send is held, and it says who is signed in now. */
async function saysWho(page, what) {
    await page.waitForSelector(ASKED);
    const title = await page.locator(ASKED).innerText();
    step(`${what}: the page says who is signed in now`, /mate is signed in now/.test(title), title);
}
async function backAgain(page) {
    await signInThere(page, ['pwuser']);
    await page.waitForSelector(ASKED, { state: 'detached' });
}
/** An organization that both may write in: only the page itself keeps the two apart. */
async function together(page) {
    const { slug } = await call(page, 'POST', '/orgs', { name: `Desk ${RUN} ${Math.random().toString(36).slice(2, 7)}` });
    await call(page, 'PUT', `/orgs/${slug}/members`, { username: 'mate', role: 'owner' });
    return slug;
}
/** Who saved the picture, of all its saves. */
const savers = async (page, project, image) => (await call(page, 'GET', `/projects/${project}/images/${image}/history`)).saves.map(({ user }) => user);
const only = (users) => users.length > 0 && users.every((user) => user === 'Play Wright');

await session('two people, a picture and an import', async () => {
    const page = await person();
    const project = await openShapes(page, 'TwoPicture', 'Bounding Box', [BOX], ['car'], 2, { org: await together(page) });
    await drawBox(page);
    const there = await otherSignsIn(page);
    await page.locator('#save-btn').click();
    await saysWho(page, 'a picture');
    step('and nothing is stored for the other', (await onServer(there, project)).length === 1);
    await axe(page, 'somebody else is signed in', '.vf-dialog');
    await snap(page, 'signed-out-other');
    await backAgain(page);
    await chipSays(page);
    const by = await savers(page, project, 'shot_1.png');
    step('back again, it is saved as the one who drew it', (await onServer(page, project)).length === 2 && only(by), by.join());

    await page.click('#viewport-btn-annotation');
    await page.click('#import-images-btn');
    const beside = await otherSignsIn(page);
    await page.setInputFiles('#import-images-zone [data-files]', [{ name: 'more.png', mimeType: 'image/png', buffer: png(64, 48) }]);
    await saysWho(page, 'an upload');
    const count = async (who) => (await call(who, 'GET', `/projects/${project}/images/page?limit=9`)).items.length;
    step('and nothing is added', await count(beside) === 2);
    await backAgain(page);
    await page.locator('#import-images-form button[type="submit"]:not(:disabled)').click();
    step('back again, the files are imported', await eventually(() => count(page), (found) => found === 3) === 3);
    forgive();
    await page.context().close();
});

await session('two people, a track of a video', async () => {
    const page = await person();
    const { name, id } = await videoProject(page, 'TwoVideo', { org: await together(page) });
    const path = `/projects/${name}/videos/${id}`;
    const track = await call(page, 'POST', `${path}/tracks`, { label: 'box' });
    for (let frame = 0; frame < 6; frame++) {
        await call(page, 'PUT', `${path}/frames/${frame}/annotations`, { draft: false, annotations: [{ type: 'rect', label: 'box', bbox: [10 + 5 * frame, 20, 30, 18], track_id: track.id }] });
    }
    await openVideo(page, name);
    await page.fill('#frame-input', '3');
    await page.keyboard.press('Enter');
    await settled(page);
    await page.locator('#track-names button').first().click();
    const there = await otherSignsIn(page);
    await page.locator('.vv-track-menu [role="menuitem"]', { hasText: 'Split at frame 3' }).click();
    await saysWho(page, 'a track split');
    const tracks = async (who) => new Set(Object.values(await call(who, 'GET', `${path}/annotations`)).flatMap(({ annotations }) => annotations.map((one) => one.track_id))).size;
    step('and is one track still', await tracks(there) === 1 && (await call(there, 'GET', `${path}/tracks`)).length === 1);
    // Longer than the page waits before it says that the server is slow.
    const waiting = () => page.locator('.vf-note', { hasText: 'Waiting for the server' }).count();
    step('and nothing says to wait for the server', await eventually(waiting, (count) => count > 0, 2500) === 0);
    step('and not said to be split', await page.locator('.vf-note', { hasText: 'is split' }).count() === 0);
    await backAgain(page);
    step('back again, it is two', await eventually(() => tracks(page), (count) => count === 2) === 2);
    step('and said to be', await eventually(() => page.locator('.vf-note', { hasText: 'is split' }).count()) === 1);
    forgive();
    await page.context().close();
});

await session('two people, a 3D box', async () => {
    const page = await person();
    const project = await openShapes(page, 'TwoSolid', '3D Bounding Box', [{ label: 'car', box3d: { cx: 0, cy: 0, cz: 6, length: 2, width: 2, height: 2, yaw: 0.4 } }], ['car'], 2, { org: await together(page) });
    await page.click('#select-mode');
    await page.mouse.click(...await onPage(page, 480, 320));
    const there = await otherSignsIn(page);
    await press(page, 'Delete');
    await page.locator('#save-btn').click();
    await saysWho(page, 'a 3D box');
    step('and it is there still', (await onServer(there, project)).length === 1);
    await backAgain(page);
    await chipSays(page);
    const by = await savers(page, project, 'shot_1.png');
    step('back again, it is deleted by the one who did', (await onServer(page, project)).length === 0 && only(by), by.join());
    forgive();
    await page.context().close();
});

await session('two people, the classes and the account', async () => {
    const page = await person();
    const project = await openShapes(page, 'TwoClasses', 'Bounding Box', [BOX], ['car', 'van'], 1, { org: await together(page) });
    await visit(page, `${BASE}/projects/${project}/settings`);
    const there = await otherSignsIn(page);
    const first = async (who) => (await call(who, 'GET', `/projects/${project}/schema`)).tasks[0].classes[0].name;
    const before = await first(there);
    await page.getByLabel('Move van up').click();
    await saysWho(page, 'the classes');
    step('and they are as they were', await first(there) === before, before);
    await backAgain(page);
    step('back again, they are saved', await eventually(() => first(page), (name) => name === 'van') === 'van');

    await visit(page, `${BASE}/settings/account`);
    await page.fill('input[name="company"]', `Mine ${RUN}`);
    const beside = await otherSignsIn(page);
    await page.locator('button', { hasText: 'Save changes' }).click();
    await saysWho(page, 'a form of the account');
    step('and the other keeps their profile', !(await beside.request.get(`${BASE}/settings/account`).then((answer) => answer.text())).includes(`Mine ${RUN}`));
    await backAgain(page);
    await page.getByText('Profile updated').first().waitFor();
    step('back again, it is saved', await page.inputValue('input[name="company"]') === `Mine ${RUN}`);
    forgive();
    await page.context().close();
});

await session('back before the answer was here', async () => {
    const page = await person();
    const project = await openShapes(page, 'Late', 'Bounding Box', [BOX]);
    await drawBox(page);
    let asked = 0;
    await page.route(/shot_1\.png\/annotations$/, (route) => {
        if (route.request().method() !== 'PUT') return route.fallback();
        asked += 1;
        return asked > 1 ? route.fallback() : route.fulfill({ status: 401, json: { error: 'unauthenticated', message: 'Not signed in' } });
    });
    await page.locator('#save-btn').click();
    await chipSays(page);
    step('a refusal of before is sent once more, by itself', asked === 2 && (await onServer(page, project)).length === 2, `${asked} ${await chip(page)}`);
    forgive();
    await page.context().close();
});

await finish();
