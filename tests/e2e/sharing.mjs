/**
 * The sharing path, end to end in a real browser.
 *
 * Covers what the API tests cannot: that the dashboard, the workspace panel
 * and the annotation page agree with the authorization rules, and that a
 * second account genuinely sees a shared project and genuinely does not see
 * a private one. Expects `tests/e2e/serve.py` running, plus accounts
 * `pwuser`, `mate` and `outsider` (password `pw-secret`).
 */

import { chromium } from 'playwright';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const PASSWORD = 'pw-secret';
// Names are unique per run so the script can be re-run against a live server.
const RUN = Date.now().toString(36);
const WORKSPACE = `Vision Lab ${RUN}`;
const PROJECT = `SharedLab${RUN}`;

let passed = 0;
let failed = 0;
const problems = [];

function step(name, ok, detail = '') {
    const tag = ok ? '  PASS ' : '  FAIL ';
    console.log(`${tag} ${name.padEnd(50)} ${detail}`);
    ok ? passed++ : failed++;
}

const browser = await chromium.launch();

async function login(username) {
    const page = await (await browser.newContext()).newPage();
    page.on('console', (m) => {
        // The isolation checks deliberately provoke refusals, which the
        // browser logs as console errors; anything else is a real defect.
        const refusal = /\b(403|404)\b/.test(m.text());
        if (m.type() === 'error' && !refusal) problems.push(`${username}: ${m.text()}`);
    });
    page.on('pageerror', (e) => problems.push(`${username} pageerror: ${e.message}`));
    await page.goto(`${BASE}/auth/login`);
    await page.fill('input[name="identifier"]', username);
    await page.fill('input[name="password"]', PASSWORD);
    await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);
    return page;
}

// ---------------------------------------------------------------- workspaces
const owner = await login('pwuser');
await owner.goto(`${BASE}/settings/organisations`, { waitUntil: 'networkidle' });
await owner.waitForSelector('.ws-card');
step('Settings > Organisations lists the personal workspace',
    (await owner.locator('.ws-badge').first().textContent()) === 'personal');

await owner.fill('.ws-create input', WORKSPACE);
await owner.click('.ws-create button');
await owner.waitForFunction((name) => [...document.querySelectorAll('.ws-name')].some((n) => n.textContent === name), WORKSPACE);
step('a shared workspace can be created from the UI',
    (await owner.locator('.ws-name', { hasText: WORKSPACE }).count()) === 1);

const shared = owner.locator('.ws-card').filter({ has: owner.locator('.ws-name', { hasText: WORKSPACE }) });
await shared.locator('.ws-invite input[name="member"]').fill('mate');
await shared.locator('.ws-invite button[type="submit"]').click();
await owner.waitForFunction((name) => {
    const card = [...document.querySelectorAll('.ws-card')].find((c) => c.querySelector('.ws-name').textContent === name);
    return card && card.querySelectorAll('.ws-member').length === 2;
}, WORKSPACE);
step('a member can be invited', (await shared.locator('.ws-member-name').allTextContents()).join(',') === 'pwuser,mate');

// ------------------------------------------------------------------ projects
await owner.goto(`${BASE}/dashboard/`, { waitUntil: 'networkidle' });
await owner.click('#new-project-btn');
await owner.waitForSelector('#project-org-group', { state: 'visible' });
const options = await owner.locator('#project-org option').allTextContents();
step('the create form offers every workspace', options.includes(WORKSPACE), options.join(' | '));
const slug = await owner.locator('#project-org option').filter({ hasText: WORKSPACE }).getAttribute('value');

const created = await owner.evaluate(async ([project, org]) => {
    const { api } = await import('/static/js/api.js');
    const d = await api.projects.create({
        name: project, description: '', setup_type: 'Bounding Box',
        classes: ['widget'], upload_id: null, target_fps: 5, org,
    });
    return `${d.org}/${d.role}`;
}, [PROJECT, slug]);
step('a project can be created in the shared workspace', created === `${slug}/owner`, created);

await owner.goto(`${BASE}/dashboard/`, { waitUntil: 'networkidle' });
const ownerCard = owner.locator(`.project-card[data-project="${PROJECT}"]`);
step('the owner sees the workspace badge', (await ownerCard.locator('.project-org').textContent()) === WORKSPACE);
const dangerOpen = async (page) => {
    await page.goto(`${BASE}/projects/${PROJECT}/settings`, { waitUntil: 'networkidle' });
    return page.locator('.vf-danger [data-action="delete"]').isEnabled();
};
step('the owner may delete it', await dangerOpen(owner));

// ------------------------------------------------------------- the invitee
const mate = await login('mate');
const mateCard = mate.locator(`.project-card[data-project="${PROJECT}"]`);
step('the invitee sees the shared project', (await mateCard.count()) === 1);
step('the invitee may annotate it', (await mateCard.locator('[data-action="classes"]').count()) === 1);
step('the invitee may not delete it', !(await dangerOpen(mate)));
step('the invitee opens the annotation page',
    (await mate.goto(`${BASE}/annotation/${PROJECT}`)).status() === 200);
step('the invitee is refused the private project',
    (await mate.goto(`${BASE}/annotation/PlaywrightDemo`)).status() === 404);

const mateWrites = await mate.evaluate(async (project) => {
    const { api } = await import('/static/js/api.js');
    try { await api.projects.addClasses(project, ['bolt']); return 'allowed'; }
    catch (e) { return `refused: ${e.message}`; }
}, PROJECT);
step('the invitee can add a class', mateWrites === 'allowed', mateWrites);

const mateDeletes = await mate.evaluate(async (project) => {
    const { api } = await import('/static/js/api.js');
    try { await api.projects.remove(project); return 'allowed'; }
    catch (e) { return 'refused'; }
}, PROJECT);
step('the invitee cannot delete the project', mateDeletes === 'refused', mateDeletes);

// ------------------------------------------------------------- the outsider
const outsider = await login('outsider');
step('an outsider does not see the project',
    (await outsider.locator(`.project-card[data-project="${PROJECT}"]`).count()) === 0);
step('an outsider is refused the shared project',
    (await outsider.goto(`${BASE}/annotation/${PROJECT}`)).status() === 404);
const outsiderReads = await outsider.evaluate(async (project) => {
    const { api } = await import('/static/js/api.js');
    try { await api.projects.classes(project); return 'leaked'; }
    catch (e) { return e.message; }
}, PROJECT);
step('an outsider is refused over the API', outsiderReads !== 'leaked', outsiderReads);
step('an outsider is refused the media route',
    (await outsider.goto(`${BASE}/projects/${PROJECT}/images/x.png`)).status() === 404);

// ----------------------------------------------------------------- viewers
await owner.goto(`${BASE}/settings/organisations`, { waitUntil: 'networkidle' });
await owner.waitForSelector('.ws-card');
const lab = owner.locator('.ws-card').filter({ has: owner.locator('.ws-name', { hasText: WORKSPACE }) });
await lab.locator('.ws-invite input[name="member"]').fill('outsider');
await lab.locator('.ws-invite select').selectOption('viewer');
await lab.locator('.ws-invite button[type="submit"]').click();
await owner.waitForFunction((name) => {
    const card = [...document.querySelectorAll('.ws-card')].find((c) => c.querySelector('.ws-name').textContent === name);
    return card && card.querySelectorAll('.ws-member').length === 3;
}, WORKSPACE);

const viewer = await login('outsider');
step('a viewer now sees the project', (await viewer.locator(`.project-card[data-project="${PROJECT}"]`).count()) === 1);
step('a viewer gets no edit actions',
    (await viewer.locator(`.project-card[data-project="${PROJECT}"] [data-action="classes"]`).count()) === 0);
const viewerWrites = await viewer.evaluate(async (project) => {
    const { api } = await import('/static/js/api.js');
    try { await api.projects.addClasses(project, ['nope']); return 'allowed'; }
    catch (e) { return 'refused'; }
}, PROJECT);
step('a viewer cannot write', viewerWrites === 'refused', viewerWrites);

console.log(`\n--- unexpected console output ---\n  ${problems.length ? problems.join('\n  ') : 'none'}`);
console.log(`\nRESULT: ${passed}/${passed + failed} steps passed, ${problems.length} console problems`);
await browser.close();
process.exit(failed || problems.length ? 1 : 0);
