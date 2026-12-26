/**
 * A plugin has the labelling guide read before anybody annotates: the editor
 * shows the guide and no error beside it, and claims the picture once it is read.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does. The plugin's rule
 * is played by the answers that the page gets.
 */
import { call, dialogOpen, finish, login, openEditor, problems, RUN, session, snap, step } from './keyboard-lib.mjs';
import { openShapes } from './shapes-lib.mjs';
import { eventually, settled } from './waits.mjs';

const page = await login('pwuser');

await session('a guide that is not read yet', async () => {
    const { slug: org } = await call(page, 'POST', '/orgs', { name: `Guided ${RUN}` });
    await call(page, 'PUT', `/orgs/${org}/members`, { username: 'mate', role: 'editor' });  // pictures are claimed where people share them
    const name = await openShapes(page, 'GuideFirst', 'Bounding Box', [], ['car'], 2, { org });
    await call(page, 'PUT', `/projects/${name}/guide`, { guide: 'Box every car.' });
    let isRead = false;
    const claims = [];
    await page.route(/\/guide$/, async (route) => {
        const response = await route.fetch();
        await route.fulfill({ response, json: { ...await response.json(), required: true, acknowledged: isRead } });
    });
    await page.route(/\/guide\/ack$/, async (route) => {
        isRead = true;
        await route.continue();
    });
    await page.route(/\/claim$/, async (route) => {
        claims.push(isRead);
        if (isRead) await route.continue();
        else await route.fulfill({ status: 403, json: { error: 'forbidden', detail: 'Read the labelling guide first', request_id: 'x' } });
    });
    await openEditor(page, name);
    step('the guide opens', await eventually(() => dialogOpen(page, 'dialog.vf-guide')));
    await eventually(() => claims.length);
    await settled(page);
    step('no error beside it', await page.locator('.vf-note').count() === 0, await page.locator('.vf-note').allInnerTexts().then((all) => all.join()));
    await snap(page, 'guide-first');
    await page.locator('dialog.vf-guide .vf-btn--primary').click();
    step('the picture is claimed once it is read', await eventually(() => claims.includes(true)));
    await settled(page);
    step('and still no error', await page.locator('.vf-note').count() === 0);
    await page.unrouteAll();
    problems.splice(0, problems.length, ...problems.filter((one) => !/status of 403|403 .*\/claim$/.test(one)));
});

await finish();
