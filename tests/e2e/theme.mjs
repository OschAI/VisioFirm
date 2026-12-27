/**
 * The light and the dark theme: chosen in the settings and in an editor's
 * Display menu, followed by every open tab, by what is drawn on a canvas and,
 * where it is asked to, by the computer's own.
 *
 * Expects `tests/e2e/serve.py` running, with `outsider`.
 */
import { BASE, RUN, call, finish, login, openVideo, session, step } from './keyboard-lib.mjs';
import { videoProject } from './video-lib.mjs';
import { eventually, settled, visit } from './waits.mjs';

const page = await login('outsider');
const theme = (on) => on.evaluate(() => document.documentElement.dataset.theme);
const turns = (on, wanted) => eventually(() => theme(on), (now) => now === wanted);
const choose = (on, name) => on.locator('[data-pref="theme"]').getByRole('button', { name, exact: true }).click();
/** The colour of the timeline's canvas in its corner, where nothing lies on it. */
const timeline = () => page.evaluate(() => {
    const canvas = document.querySelector('#timeline-canvas');
    return [...canvas.getContext('2d').getImageData(canvas.width - 3, 3, 1, 1).data].slice(0, 3);
});
const dark = (rgb) => Math.max(...rgb) < 90;

await session('light, dark and as the computer', async () => {
    await call(page, 'DELETE', '/me/preferences');
    const { name } = await videoProject(page, `Theme${RUN}`, {});
    await openVideo(page, name);
    step('an account starts light', await theme(page) === 'light' && !dark(await timeline()), await timeline());

    const settings = await page.context().newPage();
    await visit(settings, `${BASE}/settings/preferences`);
    await choose(settings, 'Dark');
    step('the page turns dark at once', await turns(settings, 'dark') === 'dark');
    step('and so does another tab', await turns(page, 'dark') === 'dark');
    step('with its timeline', dark(await eventually(timeline, dark)), await timeline());

    await page.reload({ waitUntil: 'commit' });
    await page.waitForFunction(() => document.body);
    step('a page is dark from its beginning', await theme(page) === 'dark');

    await settings.emulateMedia({ colorScheme: 'light' });
    await choose(settings, 'Like my computer');
    step('as the computer, light', await turns(settings, 'light') === 'light');
    await settings.emulateMedia({ colorScheme: 'dark' });
    step('and dark when the computer turns', await turns(settings, 'dark') === 'dark');
    await settings.reload();
    await settled(settings);
    step('and after a reload', await theme(settings) === 'dark');

    await openVideo(page, name);
    await page.locator('#display-toggle').click();
    await choose(page, 'Light');
    step("an editor's Display menu has it too", await turns(page, 'light') === 'light' && !dark(await eventually(timeline, (rgb) => !dark(rgb))));
    step('and the settings follow', await turns(settings, 'light') === 'light');
    await settings.close();
    await call(page, 'DELETE', '/me/preferences');
});
await finish();
