/**
 * The server is upgraded while a page is open: the page says so once, and
 * leaves what is not saved, and when to reload, to the person.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does. Its version stays:
 * the answers that the page gets say another.
 */
import { axe, finish, login, session, snap, step } from './keyboard-lib.mjs';
import { onPage, openShapes } from './shapes-lib.mjs';
import { eventually, settled } from './waits.mjs';

const page = await login('pwuser');
const BOX = { label: 'car', bbox: [120, 160, 160, 110] };
const note = page.locator('.vf-note', { hasText: 'VisioFirm was updated' });
const boxes = () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.length);
/** A request like those the page makes by itself. */
const ask = () => page.evaluate(async () => { await (await import('/dev/js/core/api.js')).api.projects.list(); });

await session('the server is another version by now', async () => {
    await openShapes(page, 'Updated', 'Bounding Box', [BOX]);
    await settled(page);
    step('the version it was made by is no news', await note.count() === 0);

    await page.locator('#rect-mode').click();
    await page.mouse.move(...await onPage(page, 400, 60));
    await page.mouse.down();
    await page.mouse.move(...await onPage(page, 520, 160), { steps: 4 });
    await page.mouse.up();
    await page.evaluate(() => { window.isTheSamePage = true; });
    await page.route(/\/api\/v1\//, async (route) => {
        const response = await route.fetch();
        await route.fulfill({ response, headers: { ...response.headers(), 'x-visiofirm-version': '99.0.0' } });
    });
    await ask();
    step('another version is told', await eventually(() => note.count()) === 1);
    step('and what to do', /Reload/.test(await note.innerText()), await note.innerText());
    await axe(page, 'updated', '.vf-note');
    await snap(page, 'updated');
    step('the page stays, with what is drawn', await page.evaluate(() => window.isTheSamePage) && await boxes() === 2);

    await note.getByRole('button', { name: 'Dismiss' }).click();
    await ask();
    await settled(page);
    step('put away, it does not come back', await note.count() === 0);
    await page.unrouteAll();
});

await session('servers of two versions answer in turn', async () => {
    await page.evaluate(() => sessionStorage.clear());
    await openShapes(page, 'Rolling', 'Bounding Box', []);
    let asked = 0;
    let other = '99.0.0';
    await page.route(/\/api\/v1\//, async (route) => {
        const response = await route.fetch();
        const headers = { ...response.headers() };
        if (asked++ % 2 === 0) headers['x-visiofirm-version'] = other;
        await route.fulfill({ response, headers });
    });
    for (let i = 0; i < 4; i++) await ask();
    step('one note', await eventually(() => note.count()) === 1);
    step('that does not say which of the two is older', !/before|older|newer/.test(await note.innerText()), await note.innerText());
    await page.reload();
    await settled(page);
    for (let i = 0; i < 4; i++) await ask();
    await settled(page);
    step('a reload does not bring it back', asked > 8 && await note.count() === 0);
    other = '100.0.0';
    for (let i = 0; i < 2; i++) await ask();
    step('the next upgrade is told', await eventually(() => note.count()) === 1);
    await page.unrouteAll();
});

await finish();
