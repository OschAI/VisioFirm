/**
 * What the suites of tasks and fields share: a page signed in, its problems,
 * the API, screenshots, axe, the dialogs' controls, and a project with fields.
 *
 * VF_SHOTS names a folder for screenshots.
 */
import AxeBuilder from '@axe-core/playwright';
import { eventually, launch, settled } from './waits.mjs';

export const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const SHOTS = process.env.VF_SHOTS;
export const RUN = Date.now().toString(36);
export const PROJECT = `FieldsImg${RUN}`;
const ORG = `Fields Lab ${RUN}`;

let passed = 0;
let failed = 0;
const problems = [];
const expected = new Set();

export function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(64)} ${detail}`);
    ok ? passed++ : failed++;
}

const browser = await launch();

export async function login(username) {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true })).newPage();
    page.on('console', (m) => {
        if (m.type() === 'error' && !/status of (400|404|409|412|422|503)/.test(m.text())) problems.push(`${username} console: ${m.text()}`);
    });
    page.on('pageerror', (e) => problems.push(`${username} page error: ${e.message}`));
    page.on('response', (r) => {
        if (r.status() >= 400 && r.status() !== 409 && !expected.has(r.url())) {
            problems.push(`${username} ${r.status()} ${r.url().replace(BASE, '')}`);
        }
    });
    await page.goto(`${BASE}/auth/login`);
    await page.fill('input[name="identifier"]', username);
    await page.fill('input[name="password"]', 'pw-secret');
    await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);
    return page;
}

export const call = (page, method, path, json) => page.evaluate(async ([m, p, body]) => {
    const r = await fetch(`/api/v1${p}`, {
        method: m,
        headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    const text = await r.text();
    let parsed = null;
    try { parsed = text ? JSON.parse(text) : null; } catch { parsed = text; }
    return { status: r.status, body: parsed };
}, [method, path, json]);

export const page = await login('pwuser');

export async function snap(name, target) {
    if (!SHOTS) return;
    await settled(page);
    if (target) await target.screenshot({ path: `${SHOTS}/${name}.png` });
    else await page.screenshot({ path: `${SHOTS}/${name}.png` });
}

export async function axe(name, include) {
    await page.evaluate(() => Promise.all(document.getAnimations()
        .filter((a) => a.effect?.getComputedTiming().iterations !== Infinity)
        .map((a) => a.finished.catch(() => null))));
    let builder = new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']);
    if (include) builder = builder.include(include);
    const { violations } = await builder.analyze();
    const bad = violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
    step(`axe: ${name}`, bad.length === 0,
        bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`).join('; ').slice(0, 600));
}

export const readText = async (selector) => (await page.locator(selector).allTextContents())[0] ?? '';
export const readAttr = (selector, attr) => page.locator(selector).evaluateAll(([first], name) => first?.getAttribute(name) ?? null, attr);

export const openDialog = (locator) => locator.locator('.vf-sdialog, .vf-dialog').last().waitFor({ state: 'visible' }).then(() => (
    locator.locator('.vf-sdialog[open], .vf-dialog[open]').last()
));

export async function pickOption(dialog, ariaLabel, optionText) {
    await dialog.locator(`button.vf-sel__btn[aria-label="${ariaLabel}"]`).click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: optionText }).first().click();
}

export async function fillStepper(locator, value) {
    await locator.fill(String(value));
    await locator.press('Tab');
}

/**
 * A project from the Driving scenes template with three images, in a fresh
 * organisation so that several annotators can compare passes; its images.
 */
export async function drivingScenes() {
    const orgResult = await call(page, 'POST', '/orgs', { name: ORG });
    const org = orgResult.body.slug;
    step('a fresh organisation is ready', orgResult.status === 201 && Boolean(org), String(orgResult.status));
    await call(page, 'PUT', `/orgs/${org}/members`, { username: 'mate', role: 'editor' });

    const created = await call(page, 'POST', '/projects', {
        name: PROJECT, description: 'fields session', template: 'driving_scenes', upload_id: null, org,
    });
    step('a project is created from the Driving scenes template', created.status === 201, String(created.status));
    // Three images, uploaded as the app's own route does.
    const uploaded = await page.evaluate(async (project) => {
        const form = new FormData();
        for (let i = 0; i < 3; i++) {
            const canvas = Object.assign(document.createElement('canvas'), { width: 640, height: 480 });
            const g = canvas.getContext('2d');
            g.fillStyle = `hsl(${i * 80} 30% 80%)`;
            g.fillRect(0, 0, 640, 480);
            g.fillStyle = i === 0 ? '#c33' : '#36c';
            g.fillRect(100 + i * 20, 110, 150, 150);
            form.append('files', await new Promise((done) => canvas.toBlob(done, 'image/png')), `scene${i}.png`);
        }
        const r = await fetch(`/api/v1/projects/${project}/images`, { method: 'POST', body: form });
        return r.status;
    }, PROJECT);
    step('three images are imported', uploaded === 200 || uploaded === 201, String(uploaded));
    const page1 = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/images/page?limit=20`)).body,
        (body) => (body?.items?.length ?? 0) === 3);
    return page1.items.toSorted((a, b) => a.id - b.id);
}

/** Run the suite, say how it went and end the process. */
export async function run(suite) {
    try {
        await suite();
    } catch (error) {
        step('the suite ran without throwing', false, `${error.message.split('\n').slice(0, 5).join(' | ')}`);
    }
    step('no page or console errors', problems.length === 0, problems.join(' | ').slice(0, 400));
    console.log(`\nRESULT ${passed} passed, ${failed} failed`);
    await browser.close();
    process.exit(failed ? 1 : 0);
}
