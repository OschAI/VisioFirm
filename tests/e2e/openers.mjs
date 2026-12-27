/**
 * Whatever opens over a page, from every button that opens something: it is
 * whole in the window, a dialog has the focus and keeps Tab inside, Esc closes
 * it, and the focus is back on the button. In a window of a phone, or those of
 * VF_SIZES (1280x720,390x844...).
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser`.
 */
import { BASE, finish, login, openEditor, openVideo, problems, session, step } from './keyboard-lib.mjs';
import { settled, visit } from './waits.mjs';

const WINDOWS = (process.env.VF_SIZES ?? '390x844').split(',').map((size) => size.split('x').map(Number));
const page = await login('pwuser');

/** Marks every button in sight that a press may open something with; how many there are. */
const mark = () => page.evaluate(() => {
    const host = [...document.querySelectorAll('main, header')];
    const buttons = host.flatMap((part) => [...part.querySelectorAll('button, summary')]).filter((button) =>
        !button.disabled && !button.closest('[inert]') && button.checkVisibility({ opacityProperty: true, visibilityProperty: true }));
    buttons.forEach((button, index) => { button.dataset.opener = index; });
    return buttons.length;
});

/** What floats over the page now: its name, whether a dialog, what of it is out of the window, and whether it has the focus. */
const over = () => page.evaluate(() => {
    const shown = [...document.querySelectorAll('dialog:modal, .modal.is-open, :popover-open:not(.vf-tip, .vf-tray), .sidebar.open, .vf-popover__panel, .menu-dropdown')]
        .filter((one) => one.checkVisibility({ opacityProperty: true, visibilityProperty: true })).at(-1);
    if (!shown) return null;
    const box = (shown.querySelector('.modal-content') ?? shown).getBoundingClientRect();
    const out = { top: -box.top, left: -box.left, right: box.right - innerWidth, bottom: box.bottom - innerHeight };
    return {
        name: shown.id || shown.getAttribute('aria-label') || shown.className,
        dialog: shown.matches('dialog:modal, .modal'),
        out: Object.entries(out).filter(([, px]) => px > 1).map(([side, px]) => `${Math.round(px)}px at the ${side}`).join(', '),
        focus: shown.contains(document.activeElement),
    };
});

/** What a person who is on the keyboard is on. */
const focused = () => page.evaluate(() => document.activeElement?.dataset.opener ?? document.activeElement?.tagName);

/** Press button `index` and look at what opens; the faults, and whether the page is still as it was. */
async function press(index) {
    const button = page.locator(`[data-opener="${index}"]`);
    if (!await button.count() || !await button.isVisible() || !await button.isEnabled()) return { faults: [], same: true };
    const label = (await button.evaluate((one) => one.getAttribute('aria-label') || one.innerText.trim().split('\n')[0] || one.id)).slice(0, 40);
    const [before, already] = [page.url(), await over()];
    await button.focus();
    await page.keyboard.press('Enter');
    await settled(page);
    if (page.url() !== before) return { faults: [], same: false };
    const opened = await over();
    if (!opened || opened.name === already?.name) return { faults: [], same: false };
    const faults = [];
    const fault = (text) => faults.push(`${label} -> ${opened.name}: ${text}`);
    if (opened.out) fault(`cut by the window, ${opened.out}`);
    if (opened.dialog) {
        if (!opened.focus) fault('has no focus');
        for (let i = 0; i < 25; i++) await page.keyboard.press('Tab');
        const now = await over();
        if (now && !now.focus && await focused() !== 'BODY') fault('Tab leaves it');
    }
    await page.keyboard.press('Escape');
    await settled(page);
    let left = await over();
    if (left && opened.dialog) { // a list of the dialog that Tab had opened takes the first
        await page.keyboard.press('Escape');
        await settled(page);
        left = await over();
    }
    if (left) fault('Esc does not close it');
    else if (await focused() !== String(index)) fault(`the focus goes to ${await focused()}`);
    return { faults, same: !left, opened: opened.name };
}

async function everyButton(name, open) {
    for (const [width, height] of WINDOWS) {
        await page.setViewportSize({ width, height });
        await open();
        const [faults, opened] = [[], new Set()];
        const count = await mark();
        for (let index = 0; index < count; index++) {
            const found = await press(index);
            faults.push(...found.faults);
            if (found.opened) opened.add(found.opened);
            if (found.same) continue;
            await open();
            await mark();
        }
        // Some buttons change a form, which the page then asks about.
        problems.splice(0, problems.length, ...problems.filter((problem) => !problem.endsWith('native beforeunload')));
        step(`${name} at ${width}x${height}: ${count} buttons, ${opened.size} open something`, faults.length === 0 && opened.size > 0, `\n        ${faults.join('\n        ')}`);
    }
}

const at = (path) => async () => { await visit(page, `${BASE}${path}`); await settled(page); };
await session('the dashboard and a new project', async () => {
    await everyButton('dashboard', at('/dashboard/'));
    await everyButton('new project', at('/projects/new'));
});
await session('the pages of a project', async () => {
    for (const part of ['settings', 'runs', 'analytics']) await everyButton(part, at(`/projects/Corners/${part}`));
});
await session('the images', () => everyButton('images', at('/annotation/Corners')));
await session('the image editor', () => everyButton('image editor', () => openEditor(page, 'Corners')));
await session('the video editor', () => everyButton('video editor', () => openVideo(page, 'VideoDemo')));
await session('the own settings', async () => {
    for (const part of ['preferences', 'shortcuts', 'account', 'organisations', 'security', 'assistant']) await everyButton(part, at(`/settings/${part}`));
});
await session('the admin console', async () => {
    for (const part of ['overview', 'users', 'orgs', 'projects', 'access', 'system', 'incidents', 'webhooks', 'audit']) await everyButton(part, at(`/admin/${part}`));
});
await finish();
