/**
 * What the keyboard and accessibility suites share: their sessions, signing
 * in, watching for problems, the API, screenshots, axe, and reading what an
 * editor holds.
 *
 * Any console error, page error or request that fails without being asked to
 * (`refused`) fails the run.
 */
import { basename } from 'node:path';
import AxeBuilder from '@axe-core/playwright';
import { SECONDS } from './suites.mjs';
import { allowClipboard, eventually, launch, settled, visit } from './waits.mjs';

export const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const SHOTS = process.env.VF_SHOTS;
const ONE = process.env.VF_SESSION;
const SUITE = basename(process.argv[1], '.mjs');
if (ONE && !(ONE in SECONDS[SUITE])) throw new Error(`${SUITE} has no session "${ONE}" in suites.mjs`);
export const RUN = Date.now().toString(36);

let passed = 0;
let failed = 0;
let sessions = 0;
export const problems = [];
/** Requests the test makes the server refuse: "METHOD path". */
export const refused = new Set();

export function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(70)} ${ok ? '' : detail}`);
    ok ? passed++ : failed++;
}

export const browser = await launch();

/**
 * One part of a suite, which VF_SESSION runs alone: what breaks it is a
 * failure, and the next part still runs.
 */
export async function session(name, run) {
    // run.mjs starts the sessions it has a time for: another would never run.
    if (!(name in SECONDS[SUITE])) step(`${name}: has a time in suites.mjs`, false);
    if (ONE && name !== ONE) return;
    sessions++;
    console.log(`\n== ${name}`);
    try {
        await run();
    } catch (error) {
        step(`${name}: ran to its end`, false, error.stack);
    }
}

export async function login(username, from = browser) {
    const context = await from.newContext({ viewport: { width: 1440, height: 900 } });
    await allowClipboard(context, BASE);
    const page = await context.newPage();
    watch(page, username);
    await page.goto(`${BASE}/auth/login`);
    await page.fill('input[name="identifier"]', username);
    await page.fill('input[name="password"]', 'pw-secret');
    await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);
    return page;
}

export function watch(page, who) {
    page.on('console', (m) => {
        // The browser logs every refusal; the ones asked for are checked by request below.
        if (m.type() === 'error' && !/status of 400/.test(m.text())) problems.push(`${who} console: ${m.text()}`);
    });
    page.on('pageerror', (e) => {
        // No error: see core/errorReporter.ts.
        if (!e.message.startsWith('ResizeObserver loop')) problems.push(`${who} page error: ${e.message}`);
    });
    page.on('dialog', (dialog) => {
        problems.push(`${who} native ${dialog.type()}`);
        // Leaving all the same, so one problem is not the end of every later step.
        void (dialog.type() === 'beforeunload' ? dialog.accept() : dialog.dismiss());
    });
    page.on('request', (r) => {
        // Pages work offline, and no one else is told who opens them.
        if (/^(https?|wss?):/.test(r.url()) && new URL(r.url()).host !== new URL(BASE).host) problems.push(`${who} asked another host: ${r.url()}`);
    });
    page.on('requestfailed', (r) => {
        // A page left while it loads gives up its requests.
        const why = r.failure()?.errorText;
        if (['net::ERR_ABORTED', 'NS_BINDING_ABORTED', 'cancelled'].includes(why)) return;
        // What Firefox and WebKit say of a request that a test stopped, in Chromium's words.
        problems.push(`${who} failed ${r.url()} ${/^NS_ERROR|Web Inspector/.test(why) ? 'net::ERR_FAILED' : why}`);
    });
    page.on('response', (r) => {
        const path = r.url().replace(BASE, '');
        if (r.status() >= 400 && !refused.has(`${r.request().method()} ${path}`)) problems.push(`${who} ${r.status()} ${path}`);
    });
}

export const call = (page, method, path, json) => page.evaluate(async ([m, p, body]) => {
    const r = await fetch(`/api/v1${p}`, {
        method: m, headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    return r.status === 204 ? null : r.json();
}, [method, path, json]);

export async function snap(page, name) {
    if (!SHOTS) return;
    for (const [width, height] of [[1440, 900], [1280, 720]]) {
        await page.setViewportSize({ width, height });
        await settled(page);
        await page.screenshot({ path: `${SHOTS}/${name}-${width}.png` });
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        step(`no sideways scroll: ${name} at ${width}x${height}`, overflow <= 0, `${overflow}px`);
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    await settled(page);
}

export async function axe(page, name, include) {
    await page.evaluate(() => Promise.all(document.getAnimations()
        .filter((a) => a.effect?.getComputedTiming().iterations !== Infinity).map((a) => a.finished.catch(() => null))));
    const { violations } = await new AxeBuilder({ page }).include(include)
        .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'best-practice']).analyze();
    const bad = violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
    step(`axe: ${name}`, bad.length === 0, bad.map((v) =>
        `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')} ${v.nodes[0]?.failureSummary ?? ''}`).join('; ').slice(0, 900));
}

export const chip = async (page) => (await page.locator('#save-chip').innerText()).replace(/\s+/g, ' ').trim();
/** What the save chip says, once the page has done all that was asked of it: never what it said of the save before. */
export async function chipSays(page, wanted = /^(Draft s|S)aved/) {
    await settled(page);
    return eventually(() => chip(page), (text) => wanted.test(text));
}

/** A key press as another keyboard layout sends it. */
export const layoutKey = (page, init) => page.evaluate((i) => {
    (document.activeElement ?? document.body).dispatchEvent(
        new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...i }));
}, init);

export const press = async (page, ...keys) => { for (const key of keys) await page.keyboard.press(key); };
/** Tab until the focus is on `selector`, as someone without a mouse does. */
export async function tabTo(page, selector, key = 'Tab', most = 60) {
    for (let i = 0; i < most; i++) {
        if (await page.evaluate((s) => document.activeElement?.matches(s) ?? false, selector)) return true;
        await page.keyboard.press(key);
    }
    return false;
}

/** What the image editor holds: its annotations, its selection, its tool and its view. */
export const editor = (page) => page.evaluate(async () => {
    const { editor: g } = await import('/dev/js/editor.js');
    return {
        mode: g.tool, selectedClass: g.className, task: g.task, index: g.index,
        image: decodeURIComponent((g.url ?? '').split('/').pop()),
        zoom: g.viewport.zoom, x: g.viewport.x, y: g.viewport.y, fit: g.viewport.fitZoom, grid: g.gridShown,
        selected: g.selected ? { label: g.selected.label, x: g.selected.x,
                                           attributes: g.selected.attributes ?? {} } : null,
        labels: g.annotations.map((a) => a.label),
    };
});
export const shownKey = (page, name) => page.locator(`.class-tag[data-class="${name}"] .vf-keys`).textContent();

/**
 * A project's editor, once its first image is in: from then on its keys count.
 * What is waited for is read at once: `waitForFunction` takes a promise for a yes.
 */
export async function openEditor(page, project) {
    await page.goto(`${BASE}/annotation/${project}`);
    await page.waitForSelector('#image-grid .vb-cell, #grid-view img');
    await page.locator('#viewport-btn-grid').focus();
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => document.querySelector('.image-info-text').textContent !== ''
        && document.getElementById('annotation-view').classList.contains('show'));
    await settled(page);
}

export const clearFocus = (page) => page.evaluate(() => { document.activeElement instanceof HTMLElement && document.activeElement.blur(); });
export const dialogOpen = (page, selector) => page.locator(`${selector}:modal`).count().then((n) => n > 0);

/** A video project's editor, once its first video is in. */
export async function openVideo(page, project) {
    await visit(page, `${BASE}/annotation/${project}`);
    await videoIn(page);
}

/** The first video of the open page is in, with its first frame. */
export async function videoIn(page) {
    await page.waitForFunction(() => document.querySelector('#loading-overlay')?.hidden
        && document.querySelector('#frame-total')?.textContent !== '0');
    await settled(page);
}

/** Close the browser, say how it went, and fail the process when anything did. */
export async function finish() {
    await browser.close();
    if (ONE) step(`the session "${ONE}" ran`, sessions === 1, `${sessions} did`);
    step('no console error, page error or failed request', problems.length === 0, [...new Set(problems)].join('\n        '));
    console.log(`\n${passed} passed, ${failed} failed`);
    process.exit(failed ? 1 : 0);
}
