/**
 * Every page and main dialog, checked the same way: no axe violation above
 * minor, nothing that scrolls the page sideways, no control that is cut,
 * covered or off screen, no native control, and a visible focus on each.
 * Then each main flow with the keyboard alone.
 *
 * The data is unkind on purpose: long names, sixty classes, an empty project.
 *
 * VF_SHOTS names a folder for screenshots; VF_SIZES (1280x720,1440x900...) the
 * windows to check, 1280x720 by default; VF_ONLY a part of a screen's name.
 *
 * Expects tests/e2e/serve.py running, with `pwuser`, `mate` and `outsider`.
 */
import { mkdirSync } from 'node:fs';
import AxeBuilder from '@axe-core/playwright';
import {
    BASE, RUN, browser, call, eventually, finish, login, openEditor, openVideo, press, problems, step, tabTo, watch,
} from './keyboard-lib.mjs';

const SHOTS = process.env.VF_SHOTS;
const ONLY = process.env.VF_ONLY;
const LLM = process.env.VF_LLM ?? 'http://127.0.0.1:8941/v1';
const SIZES = (process.env.VF_SIZES ?? '1280x720').split(',').map((size) => size.split('x').map(Number));
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const ORG = `Perception and Mapping Research Laboratory of the Northern Region ${RUN}`;
const LONG = `Autonomous-yard-vehicle-perception-dataset-second-collection-campaign-${RUN}`;
const EMPTY = `Nothing here yet ${RUN}`;
const IMAGE = 'front-left-camera_2026-12-17T09-15-00_yard-entrance_exposure-bracket-03.png';

// ------------------------------------------------------------------- checks
/** What is wrong with the page as it stands, as short texts. */
function layoutFaults() {
    const faults = [];
    const name = (el) => `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ''}${[...el.classList].slice(0, 2).map((c) => `.${c}`).join('')}`
        + ` "${(el.getAttribute('aria-label') ?? el.innerText ?? '').trim().replace(/\s+/g, ' ').slice(0, 30)}"`;
    const modal = [...document.querySelectorAll('dialog:modal, .modal')].filter((m) => m.checkVisibility()).at(-1);
    // What floats over the page for now: a menu, a panel, a list, the assistant.
    const open = [...document.querySelectorAll(':popover-open, .sidebar.open, .vf-popover__panel, .menu-dropdown, .vf-float, #vf-assistant')]
        .filter((panel) => panel.checkVisibility()).at(-1);
    const root = modal ?? document.body;
    const overflow = document.documentElement.scrollWidth - window.innerWidth;
    if (overflow > 0) faults.push(`the page scrolls sideways by ${overflow}px`);
    const seen = (el) => el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
    const controls = [...root.querySelectorAll('button, a[href], input, select, textarea, summary, [role="button"], [role="tab"], [tabindex="0"]')]
        .filter((el) => seen(el) && !el.closest('[inert]'));
    for (const el of controls) {
        const style = getComputedStyle(el);
        if (el.title) faults.push(`title tooltip: ${name(el)}`);
        if (el.matches('select') || (el.matches('input[type="checkbox"], input[type="radio"], input[type="range"]') && style.appearance !== 'none')
            || el.matches('input[type="number"], input[type="date"], input[type="time"], input[type="color"]')) {
            const box = el.getBoundingClientRect();
            if (box.width > 2 && box.height > 2) faults.push(`native control: ${name(el)}`);
        }
        if (el.matches('button:is(.is-active, .active, .selected, .is-on)') && !['pressed', 'selected', 'checked', 'current', 'expanded'].some((state) => el.hasAttribute(`aria-${state}`))) {
            faults.push(`shown as on, not said: ${name(el)}`);
        }
        // A field scrolls its text; anything else must show it, or end it with an ellipsis.
        const clips = style.overflowX !== 'visible' && style.textOverflow !== 'ellipsis' && !['auto', 'scroll'].includes(style.overflowX);
        if (!el.matches('input, textarea, select') && clips && el.scrollWidth > el.clientWidth + 1) faults.push(`cut text: ${name(el)}`);
        const box = el.getBoundingClientRect();
        if (box.width < 2 || box.height < 2) continue;
        const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
        // Scrolled out of its list is fine; cut off by a box that does not scroll, or by the window, is not.
        let gone = null;
        // Nothing around what is fixed to the window cuts it.
        const around = (box) => (getComputedStyle(box).position === 'fixed' ? null : box.parentElement);
        for (let up = around(el); up && !gone; up = around(up)) {
            const s = getComputedStyle(up);
            if (!/(auto|scroll|hidden|clip)/.test(s.overflowX + s.overflowY)) continue;
            const frame = up.getBoundingClientRect();
            const within = x >= frame.left && x <= frame.right && y >= frame.top && y <= frame.bottom;
            if (within && box.left >= frame.left - 3 && box.right <= frame.right + 3) continue;
            const scrolls = /(auto|scroll)/.test(s.overflowX + s.overflowY)
                && (up.scrollHeight > up.clientHeight + 1 || up.scrollWidth > up.clientWidth + 1);
            gone = scrolls ? 'scrolled' : 'cut';
        }
        if (!gone && (x < 0 || x > innerWidth || y < 0 || y > innerHeight)) gone = 'cut';
        if (gone === 'cut') faults.push(`out of sight: ${name(el)}`);
        if (gone || (open && !open.contains(el))) continue;
        const top = document.elementFromPoint(x, y);
        const label = el.closest('label') ?? (el.id ? document.querySelector(`label[for="${CSS.escape(el.id)}"]`) : null);
        // A dialog's buttons stay in view over the form that scrolls under them.
        const bar = top?.closest('.pa-foot, .vf-modal-actions');
        if (bar && bar.parentElement.contains(el) && !bar.contains(el) && getComputedStyle(bar).position === 'sticky') continue;
        if (top && !el.contains(top) && !top.contains(el) && !label?.contains(top)) faults.push(`covered by ${name(top)}: ${name(el)}`);
    }
    return faults;
}

/** Controls that look the same with the keyboard's focus as without. */
async function unfocusable(page) {
    await page.keyboard.press('Shift'); // the browser shows focus to people on the keyboard
    return page.evaluate(() => {
        const still = document.createElement('style');
        still.textContent = '*, *::before, *::after { transition: none !important; }';
        document.head.append(still);
        const modal = [...document.querySelectorAll('dialog:modal, .modal')].filter((m) => m.checkVisibility()).at(-1);
        const root = modal ?? document.querySelector(':popover-open') ?? document.body;
        const before = document.activeElement;
        const look = (el) => [el, el.parentElement, el.closest('label'), el.nextElementSibling].filter(Boolean).map((node) => {
            const s = getComputedStyle(node);
            return [s.outlineStyle === 'none' ? '' : s.outline, s.boxShadow, s.borderColor, s.backgroundColor].join('|');
        }).join('||');
        const plain = [];
        // A slider shows it on its thumb, which no script can read: see .vf-slider:focus-visible.
        for (const el of root.querySelectorAll('button, a[href], input:not(.vf-slider), textarea, summary, [tabindex="0"]')) {
            if (el.disabled || !el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
            const box = el.getBoundingClientRect();
            if (box.width < 2) continue;
            document.activeElement?.blur(); // a stepper's button lights the same ring as its field
            const off = look(el);
            el.focus({ preventScroll: true, focusVisible: true });
            if (document.activeElement !== el) continue;
            if (look(el) === off) plain.push(`${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ''} "${el.getAttribute('aria-label') ?? el.className}"`);
        }
        if (before instanceof HTMLElement) before.focus({ preventScroll: true });
        still.remove();
        return [...new Set(plain)];
    });
}

async function settle(page) {
    await page.evaluate(() => Promise.all(document.getAnimations()
        .filter((a) => a.effect?.getComputedTiming().iterations !== Infinity).map((a) => a.finished.catch(() => null))));
    await page.waitForTimeout(200);
}

async function check(page, name) {
    for (const [width, height] of SIZES) {
        await page.setViewportSize({ width, height });
        await page.mouse.move(2, height - 2);
        await settle(page);
        const at = `${name} at ${width}x${height}`;
        if (SHOTS) await page.screenshot({ timeout: 120_000, path: `${SHOTS}/${name.replace(/[^\w]+/g, '-')}-${width}.png` });
        const faults = [...new Set(await page.evaluate(layoutFaults))];
        const shown = faults.length > 10 ? [...faults.slice(0, 10), `and ${faults.length - 10} more`] : faults;
        step(`layout: ${at}`, faults.length === 0, `\n        ${shown.join('\n        ')}`);
    }
    const { violations } = await new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice']).analyze();
    const bad = violations.filter((v) => v.impact !== 'minor');
    step(`axe: ${name}`, bad.length === 0, bad.map((v) =>
        `\n        ${v.impact} ${v.id}: ${v.nodes.slice(0, 6).map((n) => n.target.join(' ')).join(', ')}${v.nodes.length > 6 ? ` +${v.nodes.length - 6}` : ''}`
        + (v.id === 'color-contrast' ? ` (${/contrast of [\d.]+ \([^)]*\)/.exec(v.nodes[0].failureSummary ?? '')?.[0] ?? ''})` : '')).join(''));
    const plain = await unfocusable(page);
    step(`focus shows: ${name}`, plain.length === 0, plain.slice(0, 12).join(', '));
}

/** Open each screen on a page of its own state and check it; one that fails to open does not stop the rest. */
async function walk(page, screens) {
    for (const [name, path, ...open] of screens) {
        if (ONLY && !name.includes(ONLY)) continue;
        try {
            await page.setViewportSize({ width: SIZES[0][0], height: SIZES[0][1] });
            if (path) await page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });
            for (const act of open) await (typeof act === 'string' ? page.locator(act).first().click() : act(page));
            await check(page, name);
        } catch (error) {
            step(`opens: ${name}`, false, error.message.split('\n').slice(0, 3).join(' | '));
        }
    }
}

// -------------------------------------------------------------------- data
async function upload(page, project, names) {
    return page.evaluate(async ([folder, files]) => {
        const form = new FormData();
        for (const [i, file] of files.entries()) {
            const canvas = Object.assign(document.createElement('canvas'), { width: 640, height: 480 });
            const g = canvas.getContext('2d');
            g.fillStyle = `hsl(${i * 70} 30% 82%)`;
            g.fillRect(0, 0, 640, 480);
            g.fillStyle = '#c33';
            g.fillRect(60 + i * 30, 60, 200, 200);
            form.append('files', await new Promise((done) => canvas.toBlob(done, 'image/png')), file);
        }
        return (await fetch(`/api/v1/projects/${encodeURIComponent(folder)}/images`, { method: 'POST', body: form })).status;
    }, [project, names]);
}

const signedOut = await (await browser.newContext()).newPage();
watch(signedOut, 'signed out');
const page = await login('pwuser');
const org = (await call(page, 'POST', '/orgs', { name: ORG })).slug;
await call(page, 'PUT', `/orgs/${org}/members`, { username: 'mate', role: 'editor' });
const classes = Array.from({ length: 60 }, (_, i) => (i === 0 ? 'articulated heavy goods vehicle with trailer' : `class ${String(i).padStart(2, '0')}`));
const long = (await call(page, 'POST', '/projects', {
    name: LONG, setup_type: 'Bounding Box', classes, org, description: 'Long names everywhere. '.repeat(12),
})).name;
const empty = (await call(page, 'POST', '/projects', { name: EMPTY, setup_type: 'Bounding Box', classes: ['car'], org })).name;
await upload(page, long, [IMAGE, ...Array.from({ length: 7 }, (_, i) => `yard-${i}.png`)]);
const archived = (await call(page, 'POST', '/projects', { name: `Finished last year ${RUN}`, setup_type: 'Bounding Box', classes: ['car'], org })).name;
await upload(page, archived, ['last.png']);
await call(page, 'POST', `/projects/${archived}/archive`);
const image = `/projects/${long}/images/${encodeURIComponent(IMAGE)}`;
const boxOf = (label, x, y) => ({ label, bbox: [x, y, 120, 90] });
await call(page, 'PUT', `${image}/annotations`, {
    annotations: [boxOf(classes[0], 20, 20), boxOf('class 02', 240, 60)], draft: true,
});
await call(page, 'PUT', `${image}/predictions`, {
    origin: 'model:yolo11n-trained-on-the-first-collection-campaign', replace: false,
    predictions: [{ ...boxOf(classes[0], 24, 22), confidence: 0.91 }, { ...boxOf('class 03', 300, 250), confidence: 0.42 }],
});
await call(page, 'POST', `${image}/comments`, { body: 'The trailer is cut by the frame. Please check the next image too, and the one after it.' });
const set = await call(page, 'POST', `${image}/sets`, { start: 'blank' });
await call(page, 'PUT', `/projects/${long}/sets/${set.id}/annotations`, { annotations: [boxOf(classes[0], 26, 20)], submit: true });
const run = (await call(page, 'GET', `/projects/${long}/runs`))[0];
await call(page, 'POST', `/projects/${long}/runs/${run.id}/evaluate`, {});
const invite = await call(page, 'POST', `/orgs/${org}/invitations`, { email: `new-${RUN}@test.local`, role: 'editor' });

const project = `/projects/${long}`;
const editorOf = (folder) => (p) => openEditor(p, folder);
const onImage = editorOf(long);
const rail = (pane) => `.ma-rail-btn[data-pane="${pane}"]`;

// ----------------------------------------------------------------- the API reference, another project's page
await signedOut.goto(`${BASE}/api/v1/docs`, { waitUntil: 'networkidle' });
// It draws the operations near the view only, so they are counted while scrolling.
const operations = new Set();
for (let i = 0; i < 100 && operations.size <= 100; i++) {
    for (const path of await signedOut.locator('.opblock-summary').allInnerTexts()) operations.add(path);
    await signedOut.mouse.wheel(0, 600);
    await signedOut.waitForTimeout(100);
}
step('the API reference opens without a network', operations.size > 100, `${operations.size} operations`);
await signedOut.evaluate(() => window.scrollTo(0, 0));
if (SHOTS) await signedOut.screenshot({ path: `${SHOTS}/api-reference-1280.png` });

// ----------------------------------------------------------------- signed out
await walk(signedOut, [
    ['sign in', '/auth/login'],
    ['sign in refused', '/auth/login', async (p) => {
        await p.fill('input[name="identifier"]', 'nobody');
        await p.fill('input[name="password"]', 'wrong');
        await p.click('button[type="submit"]');
        await p.waitForLoadState('networkidle');
    }],
    ['sign up', '/auth/register'],
    ['reset password', '/auth/reset_password'],
    ['invitation', new URL(invite.link, BASE).pathname],
]);

// ------------------------------------------------------------------ dashboard
const card = `.project-card[data-project="${long}"]`;
const cardMenu = (item) => [`${card} .menu-btn`, `${card} .menu-dropdown [data-action="${item}"]`];
await walk(page, [
    ['dashboard', '/dashboard/'],
    ['dashboard account menu', '/dashboard/', '.menu-icon'],
    ['dashboard workspace switcher', '/dashboard/', '#vf-workspace button'],
    ['dashboard card menu', '/dashboard/', `${card} .menu-btn`],
    ['dashboard overview', '/dashboard/', ...cardMenu('overview'), (p) => p.waitForTimeout(800)],
    ['dashboard import', '/dashboard/', ...cardMenu('import')],
    ['dashboard add classes', '/dashboard/', ...cardMenu('classes')],
    ['dashboard archived', '/dashboard/?archived=1'],
    ['new project', '/projects/new'],
    ['new project with tasks', '/projects/new', '.np-row[data-type="Multi-task"]'],
    ['new project for video', '/projects/new', '.np-row[data-type="Video Detection"]'],
]);

// ------------------------------------------------------------------- settings
await walk(page, [
    ['settings display', '/settings/preferences'],
    ['settings shortcuts', '/settings/shortcuts'],
    ['settings account', '/settings/account'],
    ['settings organisations', `/settings/organisations#${org}`],
    ['settings security', '/settings/security'],
    ['settings assistant', '/settings/assistant'],
    ['project settings', `${project}/settings`],
    ['project settings add a task', `${project}/settings`, '#task-add'],
    ['project settings add a field', `${project}/settings`, '#field-add'],
    ['project settings add a column', `${project}/settings`, '#column-add'],
    ['project settings as JSON', `${project}/settings`, '#schema-tab-json'],
    ['project settings copy', `${project}/settings`, '#schema-copy'],
    ['project settings template', `${project}/settings`, '#schema-template'],
    ['project settings archive', `${project}/settings`, '#danger [data-action="archive"]'],
    ['empty project settings', `/projects/${empty}/settings`],
    ['runs', `${project}/runs`],
    ['runs evaluation', `${project}/runs`, '.eval-open'],
    ['runs of an empty project', `/projects/${empty}/runs`],
    ['analytics people', `${project}/analytics`],
    ['analytics by day', `${project}/analytics`, '#an-tab-days'],
    ['analytics period', `${project}/analytics`, '#an-range .vf-sel__btn'],
    ['analytics of an empty project', `/projects/${empty}/analytics`],
]);

// ---------------------------------------------------------------------- admin
await walk(page, ['overview', 'usage', 'users', 'orgs', 'projects', 'access', 'agents', 'system', 'incidents', 'webhooks', 'audit']
    .map((section) => [`admin ${section}`, `/admin/${section}`]));
await walk(page, [
    ['admin incident', '/admin/incidents', '#admin-main tbody tr button, #admin-main tbody tr a'],
]);

// --------------------------------------------------------------- image editor
await walk(page, [
    ['grid', `/annotation/${long}`],
    ['grid as a list', `/annotation/${long}`, '#list-toggle-btn'],
    ['grid columns', `/annotation/${long}`, '#columns-btn'],
    ['grid filters', `/annotation/${long}`, '#filter-btn', '#filter-panel .vb-fb__add'],
    ['grid bulk actions', `/annotation/${long}`, '#bulk-btn'],
    ['grid assign', `/annotation/${long}`, '#image-grid .vb-check', '#assign-btn'],
    ['grid delete', `/annotation/${long}`, '#image-grid .vb-check', '#delete-images-btn'],
    ['grid import', `/annotation/${long}`, '#import-images-btn'],
    ['grid export', `/annotation/${long}`, '#export-btn'],
    ['grid pre-annotate', `/annotation/${long}`, '#ai-preannotator-btn'],
    ['grid accept above', `/annotation/${long}`, '#ai-blind-trust'],
    ['grid of an empty project', `/annotation/${empty}`],
    ['grid of an archived project', `/annotation/${archived}`],
    ['image of an archived project', null, editorOf(archived)],
    ['image', null, onImage],
    ['image prediction filter', null, onImage, '#prediction-filter-toggle'],
    ['image display', null, onImage, '#display-toggle'],
    ['image guide', null, onImage, '#guide-btn'],
    ['image comments', null, onImage, rail('comments')],
    ['image history', null, onImage, '[data-action="history.open"]'],
    ['image compare', null, onImage, async (p) => {
        await p.locator('#annotation-tabs .ma-tab', { hasText: 'Compare' }).click();
        await p.locator('#compare-panel table').first().waitFor();
    }],
    ['image palette', null, onImage, (p) => p.keyboard.press('Control+k')],
    ['image shortcuts', null, onImage, (p) => p.keyboard.press('?')],
    ['image attributes', null, onImage, (p) => p.keyboard.press('a')],
    ['image info', null, onImage, rail('info')],
    ['image skip', null, onImage, '#skip-popover > button'],
    ['oriented boxes', null, editorOf('PresetObb')],
    ['polygons', null, editorOf('PresetSeg')],
    ['image classes', null, editorOf('PresetCls')],
    ['several tasks', null, editorOf('Corners')],
    ['keypoints', null, editorOf('PoseGallery')],
    ['label map', null, editorOf('Streets')],
    ['text regions', null, editorOf('Signs')],
    ['3D boxes', null, editorOf('Yard3D')],
]);

// -------------------------------------------------------------- video and 3D
const onVideo = (folder) => (p) => openVideo(p, folder);
await walk(page, [
    ['video', null, onVideo('VideoDemo')],
    ['video tracker', null, onVideo('VideoDemo'), '#vf-tracker-btn'],
    ['video export', null, onVideo('VideoDemo'), '#export-btn'],
    ['video palette', null, onVideo('VideoDemo'), (p) => p.keyboard.press('Control+k')],
    ['video shortcuts', null, onVideo('VideoDemo'), (p) => p.keyboard.press('?')],
    ['video fields', null, onVideo('FieldsVideo')],
    ['video keypoints', null, onVideo('VideoPose')],
    ['scene', `/annotation/Room3D`, '#viewport-btn-grid', (p) => p.waitForTimeout(1500)],
]);

// ------------------------------------------------------ someone with less
const outsider = await login('outsider');
await walk(outsider, [
    ['dashboard with no project', '/dashboard/'],
]);

// ------------------------------------------------- a server that fails, or is slow
const reads = (answer) => (p) => p.route('**/api/v1/**', (route) => (route.request().method() === 'GET' ? answer(route) : route.continue()));
const fails = reads((route) => route.fulfill({
    status: 500, contentType: 'application/json',
    body: JSON.stringify({ error: { code: 'internal_error', message: 'The server could not read this: try again in a moment.' } }),
}));
const slow = reads(async (route) => { await new Promise((done) => setTimeout(done, 8000)); await route.continue().catch(() => {}); });
const troubled = await login('pwuser');
const known = problems.length;
for (const [kind, trouble] of [['failing', fails], ['slow', slow]]) {
    await trouble(troubled);
    const open = (path) => (p) => p.goto(`${BASE}${path}`, { waitUntil: 'domcontentloaded' }).then(() => p.waitForTimeout(1200));
    await walk(troubled, [
        [`${kind} overview`, null, open('/dashboard/'), ...cardMenu('overview')],
        [`${kind} runs`, null, open(`${project}/runs`)],
        [`${kind} analytics`, null, open(`${project}/analytics`)],
        [`${kind} project settings`, null, open(`${project}/settings`)],
        [`${kind} organisations`, null, open('/settings/organisations')],
        [`${kind} admin overview`, null, open('/admin/overview')],
        [`${kind} admin users`, null, open('/admin/users')],
        [`${kind} grid`, null, open(`/annotation/${long}`)],
    ]);
    await troubled.unroute('**/api/v1/**');
}
// The failed requests and what the pages logged of them were asked for.
problems.splice(known);

// ------------------------------------------------- each flow, no mouse at all
const focused = (selector) => page.evaluate((s) => document.activeElement?.closest(s) !== null, selector);
const open = (path) => page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' });

if (!ONLY) {
    await page.setViewportSize({ width: 1280, height: 720 });

    await open('/dashboard/');
    step('keyboard: the menu opens on its first link', await tabTo(page, '.menu-icon') && (await press(page, 'Enter'), true)
        && await eventually(() => focused('.sidebar a')));
    await press(page, 'Escape');
    step('keyboard: Esc closes it and gives the focus back', await focused('.menu-icon')
        && await eventually(() => page.locator('.sidebar').isHidden()));
    step('keyboard: the workspace menu moves with the arrows', await tabTo(page, '.ws-button')
        && (await press(page, 'Enter', 'ArrowDown'), true) && await focused('.ws-item:nth-of-type(2)'));
    await press(page, 'Escape');

    step('keyboard: a project card is reached', await tabTo(page, `${card} .menu-btn`, 'Tab', 200));
    await press(page, 'Enter');
    step('keyboard: its menu opens on the first item', await focused(`${card} [data-action="overview"]`));
    await press(page, 'End', 'Home', 'ArrowDown', 'ArrowDown', 'Enter');
    step('keyboard: Add classes opens on its field', await eventually(() => focused('#new-class-names')));
    for (let i = 0; i < 12; i++) await press(page, 'Tab');
    step('keyboard: Tab stays in the dialog', await page.evaluate(() =>
        document.activeElement === document.body || document.activeElement?.closest('#classes-modal') !== null));
    await page.locator('#new-class-names').focus();
    await page.keyboard.type(`forklift ${RUN}`);
    await press(page, 'Enter');
    step('keyboard: Enter adds the class', await eventually(async () =>
        (await call(page, 'GET', `${project}/classes`)).includes(`forklift ${RUN}`)));
    step('keyboard: the focus goes back to the card', await eventually(() => focused(`${card} .menu-btn`)));

    await open('/projects/new');
    const name = `By keyboard ${RUN}`;
    await tabTo(page, '#project-name', 'Tab', 200);
    await press(page, 'Control+a'); // it comes with a name suggested
    await page.keyboard.type(name);
    await tabTo(page, '#class-names');
    await page.keyboard.type('car, van');
    await tabTo(page, '#create-zone .drop-zone__link', 'Tab', 200);
    const chooser = page.waitForEvent('filechooser', { timeout: 10000 });
    await press(page, 'Enter');
    await (await chooser).setFiles([{
        name: 'dot.png', mimeType: 'image/png',
        buffer: await page.screenshot({ clip: { x: 0, y: 0, width: 320, height: 240 } }),
    }]);
    await page.locator('#create-btn:not(:disabled)').waitFor();
    await tabTo(page, '#create-btn');
    await press(page, 'Enter');
    step('keyboard: a project is created', await eventually(async () =>
        (await call(page, 'GET', '/projects')).some((p) => (p.title ?? p.name) === name || p.name === name)));
    await page.waitForLoadState('networkidle');

    await open(`/annotation/${long}`);
    step('keyboard: the export dialog opens', await tabTo(page, '#export-btn', 'Tab', 100)
        && (await press(page, 'Enter'), true) && await eventually(() => focused('#export-modal')));
    step('keyboard: a format is picked and the split is next', await tabTo(page, '.format-card')
        && (await press(page, 'Enter'), true) && await tabTo(page, '#next-export-button')
        && (await press(page, 'Enter'), true) && await page.locator('#split-tab').isVisible());
    await press(page, 'Escape');
    step('keyboard: Esc closes the export and gives the focus back', await focused('#export-btn')
        && await page.locator('#export-modal').isHidden());
    step('keyboard: an image opens from the grid', await tabTo(page, '.vb-open', 'Tab', 100)
        && (await press(page, 'Enter'), true)
        && await eventually(() => page.locator('#annotation-view.show').count()));

    await open(`${project}/runs`);
    step('keyboard: an evaluation opens', await tabTo(page, '.eval-open', 'Tab', 100)
        && (await press(page, 'Enter'), true) && await eventually(() => page.locator('#evaluation-results').isVisible()));

    await open(`${project}/analytics`);
    await tabTo(page, '#an-tab-people', 'Tab', 100);
    await press(page, 'ArrowRight');
    step('keyboard: the analytics tabs move with the arrows', await focused('#an-tab-days'));

    await open('/settings/preferences');
    const digits = () => call(page, 'GET', '/me/preferences').then((p) => JSON.stringify(p));
    const before = await digits();
    await tabTo(page, 'main input.vf-slider', 'Tab', 100);
    await press(page, 'ArrowLeft');
    step('keyboard: a preference changes', await eventually(digits, (now) => now !== before) !== before);
    await press(page, 'ArrowRight');
    await eventually(digits, (now) => now === before);

    await open('/admin/usage');
    await tabTo(page, '#admin-main .vf-sel__btn', 'Tab', 100);
    await press(page, 'Enter', 'ArrowDown', 'Enter');
    await page.waitForLoadState('networkidle');
    step('keyboard: the usage period is picked', await page.locator('#admin-main table, #admin-main svg').count() > 0);
}

// ------------------------------------------------- the assistant, which an account's first model brings
await walk(page, [
    ['settings assistant with a model', '/settings/assistant', async (p) => {
        await p.selectOption('#provider-preset', { label: 'Other' });
        for (const [field, value] of [['name', 'Scripted'], ['base_url', LLM], ['model', 'fake-vision'], ['api_key', 'sk-e2e']]) {
            await p.fill(`#provider-form input[name="${field}"]`, value);
        }
        await p.click('#provider-form button[type="submit"]');
        await p.waitForSelector('#providers-feedback .vf-flash');
    }],
    ['assistant', '/dashboard/', '.vf-assistant-launcher'],
]);
// Its button floats over every page of the account: leave none for the suites after this one.
for (const provider of await call(page, 'GET', '/agent/providers')) await call(page, 'DELETE', `/agent/providers/${provider.id}`);

await finish();
