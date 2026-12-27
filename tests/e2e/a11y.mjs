/**
 * Every page and main dialog, checked the same way: no axe violation above
 * minor, nothing that scrolls the page sideways, no control that is cut,
 * covered or off screen, no native control, and a visible focus on each.
 * Then each main flow with the keyboard alone.
 *
 * The data is unkind on purpose: long names, sixty classes, an empty project.
 *
 * VF_SHOTS names a folder for screenshots; VF_SIZES (1280x720,1440x900...) the
 * windows to check, a laptop's and a phone's by default; VF_SESSION one session of the suite,
 * VF_ONLY a part of a screen's name.
 *
 * Expects tests/e2e/serve.py running, with `pwuser`, `mate` and `outsider`.
 */
import {
    BASE, RUN, browser, call, finish, login, openEditor, openVideo, press, problems, session, step, tabTo, watch,
} from './keyboard-lib.mjs';
import { walk } from './page-checks.mjs';
import { eventually, hold, settled, visit } from './waits.mjs';

const SHOTS = process.env.VF_SHOTS;
const ONLY = process.env.VF_ONLY;
const LLM = process.env.VF_LLM ?? 'http://127.0.0.1:8941/v1';

// The run first: an address keeps only the start of a long name.
const ORG = `${RUN} Perception and Mapping Research Laboratory of the Northern Region`;
const LONG = `Autonomous-yard-vehicle-perception-dataset-second-collection-campaign-${RUN}`;
const EMPTY = `Nothing here yet ${RUN}`;
const IMAGE = 'front-left-camera_2026-12-17T09-15-00_yard-entrance_exposure-bracket-03.png';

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
// One above it in the settings, so that the page opens scrolled to it.
await call(page, 'POST', '/orgs', { name: `Another laboratory ${RUN}` });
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
await session('signed out', async () => {
    await visit(signedOut, `${BASE}/api/v1/docs`);
    // It draws the operations near the view only, so they are counted while scrolling.
    const operations = new Set();
    for (let i = 0; i < 100 && operations.size <= 100; i++) {
        for (const path of await signedOut.locator('.opblock-summary').allInnerTexts()) operations.add(path);
        await signedOut.mouse.wheel(0, 600);
        await settled(signedOut);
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
            await settled(p);
        }],
        ['sign up', '/auth/register'],
        ['reset password', '/auth/reset_password'],
        ['invitation', new URL(invite.link, BASE).pathname],
    ]);
});

// ------------------------------------------------------------------ dashboard
const card = `.project-card[data-project="${long}"]`;
const cardMenu = (item) => [`${card} .menu-btn`, `${card} .menu-dropdown [data-action="${item}"]`];
await session('dashboard', async () => {
    await walk(page, [
        ['dashboard', '/dashboard/'],
        ['dashboard account menu', '/dashboard/', '.menu-icon'],
        ['dashboard workspace switcher', '/dashboard/', '#vf-workspace button'],
        ['dashboard card menu', '/dashboard/', `${card} .menu-btn`],
        ['dashboard overview', '/dashboard/', ...cardMenu('overview'), (p) => settled(p)],
        ['dashboard import', '/dashboard/', ...cardMenu('import')],
        ['dashboard add classes', '/dashboard/', ...cardMenu('classes')],
        ['dashboard archived', '/dashboard/?archived=1'],
        ['new project', '/projects/new'],
        ['new project with tasks', '/projects/new', '.np-row[data-type="Multi-task"]'],
        ['new project for video', '/projects/new', '.np-row[data-type="Video Detection"]'],
    ]);
});

// ------------------------------------------------------------------- settings
await session('settings', async () => {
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
});

// ---------------------------------------------------------------------- admin
await session('admin', async () => {
    await walk(page, ['overview', 'usage', 'users', 'orgs', 'projects', 'access', 'agents', 'system', 'incidents', 'webhooks', 'audit']
        .map((section) => [`admin ${section}`, `/admin/${section}`]));
    await walk(page, [
        ['admin incident', '/admin/incidents', '#admin-main tbody tr button, #admin-main tbody tr a'],
    ]);
});

// --------------------------------------------------------------- image editor
await session('image grid', async () => {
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
    ]);
});

await session('image editor', async () => {
    await walk(page, [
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
});

// -------------------------------------------------------------- video and 3D
const onVideo = (folder) => (p) => openVideo(p, folder);
await session('video and 3D', async () => {
    await walk(page, [
        ['video', null, onVideo('VideoDemo')],
        ['video tracker', null, onVideo('VideoDemo'), async (p) => {
            await p.click('#vf-tracker-btn');
            await p.locator('.method-option:visible').first().waitFor();
        }],
        ['video export', null, onVideo('VideoDemo'), '#export-btn'],
        ['video palette', null, onVideo('VideoDemo'), (p) => p.keyboard.press('Control+k')],
        ['video shortcuts', null, onVideo('VideoDemo'), (p) => p.keyboard.press('?')],
        ['video fields', null, onVideo('FieldsVideo')],
        ['video keypoints', null, onVideo('VideoPose')],
        ['scene', `/annotation/Room3D`, '#viewport-btn-grid', (p) => settled(p)],
    ]);
});

// ------------------------------------------------------ someone with less
await session('no project', async () => {
    await walk(await login('outsider'), [
        ['dashboard with no project', '/dashboard/'],
    ]);
});

// ------------------------------------------------- a server that fails, or is slow
const reads = (answer) => (p) => p.route('**/api/v1/**', (route) => (route.request().method() === 'GET' ? answer(route) : route.continue()));
const fails = reads((route) => route.fulfill({
    status: 500, contentType: 'application/json',
    body: JSON.stringify({ error: { code: 'internal_error', message: 'The server could not read this: try again in a moment.' } }),
}));
const slow = async (p) => { await hold(p, (url) => url.pathname.startsWith('/api/v1/')); };
for (const [kind, trouble] of [['failing', fails], ['slow', slow]]) {
    await session(`a ${kind} server`, async () => {
        const troubled = await login('pwuser');
        const known = problems.length;
        await trouble(troubled);
        const open = (path) => (p) => p.goto(`${BASE}${path}`, { waitUntil: 'domcontentloaded' }).then(() => settled(p));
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
        await troubled.close();
        // The failed requests and what the page logged of them were asked for.
        problems.splice(known);
    });
}

// ------------------------------------------------- each flow, no mouse at all
const focused = (selector) => page.evaluate((s) => document.activeElement?.closest(s) !== null, selector);
const open = (path) => visit(page, `${BASE}${path}`);

if (!ONLY) await session('the keyboard alone', async () => {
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

    // Listened for before the page opens: Playwright takes a moment to catch the file picker.
    const buffer = await page.screenshot({ clip: { x: 0, y: 0, width: 320, height: 240 } });
    page.once('filechooser', (chooser) => chooser.setFiles([{ name: 'dot.png', mimeType: 'image/png', buffer }]));
    await open('/projects/new');
    const name = `By keyboard ${RUN}`;
    await tabTo(page, '#project-name', 'Tab', 200);
    await press(page, 'ControlOrMeta+a'); // it comes with a name suggested
    await page.keyboard.type(name);
    await tabTo(page, '#class-names');
    await page.keyboard.type('car, van');
    await tabTo(page, '#create-zone .drop-zone__link', 'Tab', 200);
    await press(page, 'Enter');
    await page.locator('#create-btn:not(:disabled)').waitFor();
    await tabTo(page, '#create-btn');
    await press(page, 'Enter');
    // Once it has it, the page moves to the project by itself: asked before, the answer could be lost on the way.
    await page.waitForURL(/\/annotation\//);
    await settled(page);
    step('keyboard: a project is created', await eventually(async () =>
        (await call(page, 'GET', '/projects')).some((p) => (p.title ?? p.name) === name || p.name === name)));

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
    await settled(page);
    step('keyboard: the usage period is picked', await page.locator('#admin-main table, #admin-main svg').count() > 0);
});

// ------------------------------------------------- the assistant, which an account's first model brings
await session('assistant', async () => {
    await walk(page, [
        ['settings assistant with a model', '/settings/assistant', async (p) => {
            await p.selectOption('#provider-preset', { label: 'Other' });
            for (const [field, value] of [['name', 'Scripted'], ['base_url', LLM], ['model', 'fake-vision'], ['api_key', 'sk-e2e']]) {
                await p.fill(`#provider-form input[name="${field}"]`, value);
            }
            await p.click('#provider-form button[type="submit"]');
            await p.waitForSelector('#providers-feedback .vf-flash');
        }],
        ['image comments beside the assistant', null, onImage, rail('comments')],
        ['assistant', '/dashboard/', '.vf-assistant-launcher'],
    ]);
    // Its button floats over every page of the account: leave none for the sessions after this one.
    for (const provider of await call(page, 'GET', '/agent/providers')) await call(page, 'DELETE', `/agent/providers/${provider.id}`);
});

await finish();
