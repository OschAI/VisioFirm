/**
 * Workspaces, invitations and the admin console, in a real browser.
 *
 * The switcher in the top bar (desktop and narrow), the dashboard it filters,
 * an invitation link that signs a new person up into a workspace, every
 * section of the admin console, and the page a non-administrator gets there.
 * Expects `tests/e2e/serve.py` running: `pwuser` (password `pw-secret`) is
 * the install's first account, so its administrator.
 */


import { launch, settled, visit } from './waits.mjs';
const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const SHOTS = process.env.VF_SHOTS;
const RUN = Date.now().toString(36);
const LAB = `Robotics ${RUN}`;
const PARTNERS = `Imaging ${RUN}`;
const NEWCOMER = `new${RUN}`;

let passed = 0;
let failed = 0;
const problems = [];

function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(58)} ${detail}`);
    ok ? passed++ : failed++;
}

const browser = await launch();

async function open(viewport = { width: 1440, height: 900 }) {
    const page = await (await browser.newContext({ viewport })).newPage();
    page.on('console', (m) => {
        // The refusal checks provoke 403s on purpose; anything else is a defect.
        if (m.type() === 'error' && !/\b403\b/.test(m.text())) problems.push(m.text());
    });
    page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
    return page;
}

async function login(page, username, password = 'pw-secret') {
    await page.goto(`${BASE}/auth/login`);
    await page.fill('input[name="identifier"]', username);
    await page.fill('input[name="password"]', password);
    await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);
}

async function openSwitcher(page) {
    await page.locator('#vf-workspace:not([hidden]) .ws-button').click();
    await page.locator('.ws-menu:not([hidden])').waitFor();
}

try {
    const admin = await open();
    await login(admin, 'pwuser');

    // ------------------------------------------------------------- organisations
    const slugs = await admin.evaluate(async ([lab, partners, run]) => {
        const { api } = await import('/dev/js/core/api.js');
        const one = await api.orgs.create(lab);
        const two = await api.orgs.create(partners);
        // A logo for one of them, drawn here: the other keeps its generated emblem.
        const canvas = new OffscreenCanvas(300, 200);
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = '#f59e0b';
        ctx.fillRect(0, 0, 300, 200);
        ctx.fillStyle = '#7c2d12';
        ctx.beginPath();
        ctx.arc(150, 100, 70, 0, Math.PI * 2);
        ctx.fill();
        const blob = await canvas.convertToBlob({ type: 'image/png' });
        await api.orgs.setLogo(two.slug, new File([blob], 'logo.png', { type: 'image/png' }));
        await api.orgs.setMember(one.slug, 'mate', 'editor');
        await api.projects.create({ name: `Lab${run}`, setup_type: 'Bounding Box', classes: ['car'], org: one.slug });
        await api.projects.create({ name: `Mine${run}`, setup_type: 'Bounding Box', classes: ['car'], org: null });
        // One finished image, so the console has work to count today.
        const photo = new OffscreenCanvas(64, 48);
        photo.getContext('2d').fillRect(8, 8, 20, 20);
        const files = new FormData();
        files.append('files', new File([await photo.convertToBlob({ type: 'image/png' })], 'one.png', { type: 'image/png' }));
        await fetch(`/api/v1/projects/Lab${run}/images`, { method: 'POST', body: files });
        await fetch(`/api/v1/projects/Lab${run}/images/one.png/annotations`, {
            method: 'PUT', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ annotations: [{ label: 'car', bbox: [8, 8, 20, 20] }] }),
        });
        return [one.slug, two.slug];
    }, [LAB, PARTNERS, RUN]);
    const [labSlug, partnersSlug] = slugs;

    // ------------------------------------------------------------------ switcher
    await visit(admin, `${BASE}/dashboard/?workspace=all`);
    await openSwitcher(admin);
    const items = await admin.locator('.ws-menu .ws-item .ws-item__text').allInnerTexts();
    step('the menu lists All, Personal and each shared one',
        items[0].startsWith('All workspaces') && items.some((t) => t.startsWith('Personal'))
            && items.some((t) => t.startsWith(LAB)) && items.some((t) => t.startsWith(PARTNERS)), items.length);
    const roles = await admin.locator('.ws-menu .ws-item__role').allInnerTexts();
    step('each workspace shows your role', roles.length === items.length - 1
        && roles.every((r) => ['owner', 'editor', 'viewer'].includes(r)), roles.join(','));
    const links = await admin.locator('.ws-menu .ws-link').allInnerTexts();
    step('create and settings links', links.some((t) => t.includes('Create a workspace')) && links.some((t) => t.includes('Workspace settings')));
    step('nothing else in the menu', !(await admin.locator('.ws-menu').innerText()).includes('null'));
    const emblems = await admin.locator('.ws-menu .ws-item').evaluateAll((rows) => rows.map((r) => {
        const mark = r.querySelector('.vf-emblem');
        return mark.querySelector('img') ? 'logo' : mark.querySelector('svg path') ? 'mark' : mark.classList.contains('vf-emblem--all') ? 'all' : 'none';
    }));
    step('generated marks and an uploaded logo', emblems.includes('logo') && emblems.filter((e) => e === 'mark').length >= 2, emblems.join(','));
    if (SHOTS) {
        await admin.screenshot({ path: `${SHOTS}/ws-menu-desktop.png`, clip: { x: 0, y: 0, width: 720, height: 520 } });
        await admin.locator('.ws-item', { hasText: LAB }).locator('.vf-emblem').screenshot({ path: `${SHOTS}/emblem-generated.png` });
        await admin.locator('.ws-item', { hasText: PARTNERS }).locator('.vf-emblem').screenshot({ path: `${SHOTS}/emblem-logo.png` });
    }
    const allCards = await admin.locator('.project-card').count();
    step('the All view tags each card with its workspace',
        (await admin.locator(`.project-card[data-project="Lab${RUN}"] .project-org`).innerText()).includes(LAB)
            && (await admin.locator(`.project-card[data-project="Mine${RUN}"] .project-org`).innerText()).includes('Personal'));

    await admin.locator('.ws-item', { hasText: LAB }).click();
    await admin.waitForFunction((name) => document.querySelector('#dash-title')?.textContent === name, LAB);
    await settled(admin);
    step('choosing a workspace filters the dashboard',
        await admin.locator(`.project-card[data-project="Lab${RUN}"]`).count() === 1
            && await admin.locator(`.project-card[data-project="Mine${RUN}"]`).count() === 0
            && await admin.locator('.project-card').count() < allCards);
    step('the head names it and your role', (await admin.locator('#dash-title').innerText()) === LAB
        && (await admin.locator('#dash-sub').innerText()).includes('you are an owner'));
    step('the banner shows its members and an Invite button',
        (await admin.locator('#ws-banner').innerText()).includes('2 members') && await admin.locator('#ws-invite').count() === 1);
    step('the button names where new projects go', (await admin.locator('#new-project-btn').innerText()).includes(`in ${LAB}`));
    step('the switcher shows the choice', (await admin.locator('.ws-button__name').innerText()) === LAB);
    const remembered = await admin.evaluate(async () => (await fetch('/api/v1/me/preferences')).json());
    step('the choice is saved with the account', remembered.workspace === labSlug, remembered.workspace);
    await visit(admin, `${BASE}/projects/new`);
    await admin.waitForFunction(() => document.querySelectorAll('#project-org option').length > 1);
    step('new projects default to it', (await admin.locator('#project-org').inputValue()) === labSlug);

    // narrow screens
    const phone = await open({ width: 390, height: 844 });
    await login(phone, 'pwuser');
    await openSwitcher(phone);
    const box = await phone.locator('.ws-menu').boundingBox();
    step('on a phone the menu fits the screen', box && box.x >= 0 && box.x + box.width <= 390, box ? `${Math.round(box.x)}+${Math.round(box.width)}` : '');
    if (SHOTS) await phone.screenshot({ path: `${SHOTS}/ws-menu-narrow.png` });
    await phone.context().close();

    // --------------------------------------------------------------- invitations
    await visit(admin, `${BASE}/settings/organisations#${labSlug}-invite`);
    const form = admin.locator(`#${labSlug}-invite`);
    await form.waitFor();
    await form.locator('select.ws-role').selectOption('viewer');
    await form.locator('button[type="submit"]').click();
    const linkField = form.locator('.ws-link-field');
    await linkField.waitFor();
    const link = await linkField.inputValue();
    step('an owner makes an invite link', link.includes('/auth/invite/'), link.slice(0, 48));
    await admin.reload();
    await settled(admin);
    step('pending invitations are listed', await admin.locator(`#${labSlug} .ws-pending`).count() === 1);

    const stranger = await open();
    await visit(stranger, link);
    step('the link leads a stranger to sign up', stranger.url().includes('/auth/register?invite=')
        && (await stranger.locator('#invite-note').innerText()).includes(LAB));
    await stranger.fill('input[name="username"]', NEWCOMER);
    await stranger.fill('input[name="email"]', `${NEWCOMER}@test.local`);
    await stranger.fill('input[name="password"]', 'pw-secret-new');
    await Promise.all([stranger.waitForURL(/dashboard/), stranger.click('button[type="submit"]')]);
    await settled(stranger);
    step('and lands in the workspace', (await stranger.locator('#dash-title').innerText()) === LAB
        && await stranger.locator(`.project-card[data-project="Lab${RUN}"]`).count() === 1);
    step('as the role the link carried', (await stranger.locator('#dash-sub').innerText()).includes('a viewer')
        && await stranger.locator('#ws-invite').count() === 0);

    // Their account is newer than the workspace, which is then first in the list.
    const newProjectGoesTo = async (workspace) => {
        await stranger.evaluate((slug) => fetch('/api/v1/me/preferences', {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ workspace: slug }),
        }), workspace);
        await visit(stranger, `${BASE}/projects/new`);
        await stranger.locator('#project-org-group').waitFor();
        return stranger.locator('#project-org option:checked').textContent();
    };
    step('with all workspaces shown, a new project of theirs is private', await newProjectGoesTo(null) === 'My workspace');
    step('with one chosen, it goes there', await newProjectGoesTo(labSlug) === LAB);

    // Signed in already: the link asks, and only the Accept button joins.
    const existing = await open();
    await login(existing, 'outsider');
    await visit(existing, link);
    const asked = await existing.locator('#invite-note').innerText();
    const members = async () => (await admin.evaluate(async (slug) => {
        const { api } = await import('/dev/js/core/api.js');
        return (await api.orgs.members(slug)).map((m) => m.username);
    }, labSlug));
    step('a signed-in account is asked before it joins', asked.includes(LAB) && asked.includes('viewer')
        && asked.includes('pwuser') && await existing.locator('#invite-note .vf-emblem').count() === 1
        && !(await members()).includes('outsider'), asked.replace(/\s+/g, ' ').trim());
    await Promise.all([existing.waitForURL(/dashboard/), existing.click('#invite-accept')]);
    await settled(existing);
    step('and joins when it accepts', (await existing.locator('#dash-title').innerText()) === LAB
        && (await members()).includes('outsider'));
    await existing.context().close();
    await admin.evaluate(async (slug) => {
        const { api } = await import('/dev/js/core/api.js');
        await api.orgs.removeMember(slug, 'outsider');
    }, labSlug);

    await admin.locator(`#${labSlug} .ws-cancel`).click();
    await admin.waitForFunction((slug) => !document.querySelector(`#${slug} .ws-pending`), labSlug);
    step('an owner cancels it', await admin.locator(`#${labSlug} .ws-pending`).count() === 0);

    // ------------------------------------------------------------ admin console
    await visit(admin, `${BASE}/admin`);
    await admin.locator('.adm-kpi').first().waitFor();
    await settled(admin);
    const kpis = await admin.locator('.adm-kpi').count();
    const users = Number(await admin.locator('.adm-kpi').first().locator('.adm-kpi__value').innerText());
    step('the overview shows its tiles', kpis === 7 && users >= 5, `${kpis} tiles, ${users} users`);
    step('and its panels', await admin.locator('.adm-panel h2').count() >= 6);
    step('work per day counts the image finished today', await admin.locator('.adm-chart .adm-col').count() === 30
        // Other suites on the same server finish images too: at least ours.
        && /: [1-9]\d* by people/.test(await admin.locator('.adm-chart .adm-col').last().getAttribute('data-tip')));
    if (SHOTS) await admin.screenshot({ path: `${SHOTS}/admin-overview.png`, fullPage: true });

    await admin.locator('.adm-panel h2 a', { hasText: 'By workspace' }).click();
    await admin.waitForURL(/\/admin\/usage/);
    await admin.locator('.adm-table').waitFor();
    await settled(admin);
    step('a panel opens its deeper page', admin.url().endsWith('/admin/usage') && (await admin.locator('.adm-head h1').innerText()) === 'Usage');
    await admin.locator('.adm-range').nth(1).selectOption('90');
    await settled(admin);
    step('with a period to choose', (await admin.locator('.adm-axis span').first().innerText()).length === 10);
    if (SHOTS) await admin.screenshot({ path: `${SHOTS}/admin-usage.png`, fullPage: true });

    const sections = ['users', 'orgs', 'projects', 'access', 'agents', 'system', 'audit'];
    for (const section of sections) {
        await admin.locator(`.adm-nav[data-section="${section}"]`).click();
        await admin.waitForURL(new RegExp(`/admin/${section}$`));
        await settled(admin);
        const error = await admin.locator('#admin-main .vf-flash-error').count();
        step(`the ${section} section loads`, error === 0 && (await admin.locator('.adm-head h1').count()) === 1);
    }
    await visit(admin, `${BASE}/admin/users`);
    await admin.locator('.adm-table tbody tr').first().waitFor();
    step('users lists the newcomer', (await admin.locator('.adm-table').innerText()).includes(NEWCOMER));
    await visit(admin, `${BASE}/admin/projects`);
    await admin.locator('.adm-table tbody tr').first().waitFor();
    step('projects shows names and sizes', (await admin.locator('.adm-table').innerText()).includes(`Lab${RUN}`));
    await visit(admin, `${BASE}/admin/access`);
    await admin.locator('.adm-opt[data-mode="invite"]').click();
    await admin.locator('.adm-opt.is-on[data-mode="invite"]').waitFor();
    const signupPage = await (await browser.newContext()).newPage();
    await signupPage.goto(`${BASE}/auth/register`);
    step('invite-only closes the open sign-up form', await signupPage.locator('#signup-refused').count() === 1);
    await admin.locator('.adm-opt[data-mode="open"]').click();
    await admin.locator('.adm-opt.is-on[data-mode="open"]').waitFor();
    await signupPage.reload();
    step('open brings it back', await signupPage.locator('form[action="/auth/register"]').count() === 1);
    await signupPage.context().close();
    await visit(admin, `${BASE}/admin/audit`);
    await admin.locator('.adm-table tbody tr').first().waitFor();
    const audit = await admin.locator('.adm-table').innerText();
    step('the audit log records the invitation and the sign-up',
        audit.includes('invitation.created') && audit.includes('user.signed_up') && audit.includes('settings.signup'));

    // ---------------------------------------------------------------- refusal
    const refused = await stranger.goto(`${BASE}/admin`);
    step('a non-administrator gets a 403 page, not a trace', refused.status() === 403
        && await stranger.locator('#admin-refused').count() === 1
        && (await stranger.locator('#admin-refused').innerText()).includes('Only an install administrator can do this'));
    if (SHOTS) await stranger.screenshot({ path: `${SHOTS}/admin-refused.png` });
    const api = await stranger.evaluate(async () => {
        const response = await fetch('/api/v1/admin/overview');
        return [response.status, (await response.json()).error];
    });
    step('and the API answers admin_required', api[0] === 403 && api[1] === 'admin_required', api.join(' '));
    step('no admin link in their menu', await stranger.locator('a[href="/admin"]').count() === 0);

    // Leave pwuser on every workspace for the suites that run after this one.
    await admin.evaluate(() => fetch('/api/v1/me/preferences', {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ workspace: null }),
    }));
} catch (error) {
    step('session completed', false, String(error).split('\n')[0]);
}

console.log(`\n--- unexpected console output ---\n  ${problems.length ? problems.join('\n  ') : 'none'}`);
console.log(`\nRESULT: ${passed}/${passed + failed} steps passed, ${problems.length} console problems`);
await browser.close();
process.exit(failed || problems.length ? 1 : 0);
