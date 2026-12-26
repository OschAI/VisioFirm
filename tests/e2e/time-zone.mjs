/**
 * What was just made is made just now, wherever the reader is: every time of the
 * server's has its zone, and the page shows it in the reader's own.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { browser, call, finish, login, openEditor, session, step } from './keyboard-lib.mjs';
import { openShapes } from './shapes-lib.mjs';

for (const timezoneId of ['Asia/Kolkata', 'America/New_York']) await session(`read in ${timezoneId}`, async () => {
    const page = await login('pwuser', { newContext: (options) => browser.newContext({ ...options, timezoneId }) });
    const name = await openShapes(page, 'Zones', 'Bounding Box', []);
    await call(page, 'POST', `/projects/${name}/images/shot_1.png/flags`, { reason: 'Look again' });
    await openEditor(page, name);
    const flagged = page.locator('#comment-list time');
    await flagged.waitFor({ state: 'attached' });
    step('a flag just raised', await flagged.textContent() === 'just now', await flagged.textContent());
    const lists = { projects: '/projects', versions: `/projects/${name}/schema/versions`, flags: `/projects/${name}/flags` };
    for (const [what, path] of Object.entries(lists)) {
        const [made] = await call(page, 'GET', path);
        const minutes = await page.evaluate((iso) => Math.abs(Date.now() - new Date(iso)) / 60_000, made.created_at);
        step(`the newest of the ${what}`, minutes < 5, made.created_at);
    }
    await page.context().close();
});

await finish();
