/**
 * How the browser suites wait: for what the page does, never for time to go by.
 *
 *     settled(page)          the page has done all that was asked of it
 *     visit(page, url)       it is open, and has done all it does by itself
 *     eventually(read, ok)   what the page or the server says has become so
 *     hold(page, pattern)    answers that come when the suite says so
 *     nothingFor(ms)         time that is the point itself: something must not happen in it, or a hand is held still
 *
 * `tools/guards` refuses any other wait in a suite.
 */
import { setTimeout as pause } from 'node:timers/promises';
import * as engines from 'playwright';

/** How long a page may be busy before that is the failure: a model may be loading, on a machine that has much else to do. */
const BUSY_LIMIT = 120_000;
/** And how long after it something may take to become so. */
const LIMIT = 30_000;
/** What a page puts off for longer is not awaited: a note that goes by itself, another try at a save. */
const SOON = 1000;

/** The requests of each page without their answer, and how many it ever made. */
const asked = new WeakMap();
/** Those of them that a suite holds back. */
const held = new WeakSet();

/** Runs in every page before its own scripts: keeps what it still has to do. */
function keepCount(soon) {
    const due = new Map();
    let fetches = 0;
    // A timer that a timer or a drawing sets is a clock, such as a countdown or a pulse, and never ends.
    let clock = false;
    const byClock = (run) => (...args) => {
        clock = true;
        try {
            run(...args);
        } finally {
            clock = false;
        }
    };
    const { setTimeout: later, clearTimeout: forget, requestAnimationFrame: draw, fetch: ask, createImageBitmap: decode } = window;
    window.setTimeout = (run, delay = 0, ...args) => {
        const id = later(byClock(() => {
            due.delete(id);
            run(...args);
        }), delay);
        if (!clock && delay <= soon) due.set(id, delay);
        return id;
    };
    window.clearTimeout = (id) => {
        due.delete(id);
        forget(id);
    };
    window.requestAnimationFrame = (run) => draw(byClock(run));
    const counted = (run) => async (...args) => {
        fetches++;
        try {
            return await run(...args);
        } finally {
            fetches--;
        }
    };
    window.fetch = counted(ask);
    // A picture that has come is decoded before it shows.
    window.createImageBitmap = counted(decode);
    const moving = (animation) => {
        const { endTime, activeDuration } = animation.effect?.getComputedTiming() ?? {};
        return animation.playState === 'running' && Number.isFinite(activeDuration) && endTime - animation.currentTime <= soon;
    };
    const loads = (video) => !video.error && (video.seeking || (video.networkState === video.NETWORK_LOADING && video.readyState < video.HAVE_CURRENT_DATA));
    /** What is left to do after two more frames; what is held back, `fetched` of it by scripts, is no matter. */
    window.stillToDo = async ({ fetched, inAll }) => {
        for (let i = 0; i < 2; i++) await new Promise((next) => { draw(next); });
        return [
            ...document.readyState === 'complete' || (inAll && document.readyState === 'interactive') ? [] : ['the page loads'],
            ...[...due.values()].map((delay) => `a timer of ${delay} ms`),
            ...fetches > fetched ? [`${fetches - fetched} fetches`] : [],
            ...[...document.querySelectorAll('video')].filter(loads).map(() => 'a video goes to its frame'),
            // Nobody needs to watch: it is taken to its place, and has two frames to be seen there.
            ...document.getAnimations().filter(moving).map((animation) => {
                animation.finish();
                return `${animation.effect.target?.className} moves`;
            }),
        ];
    };
}

function follow(context) {
    void context.addInitScript(keepCount, SOON);
    context.on('page', (page) => {
        const open = new Set();
        const requests = { open, made: 0 };
        asked.set(page, requests);
        page.on('request', (request) => {
            open.add(request);
            requests.made++;
        });
        page.on('requestfinished', (request) => open.delete(request));
        page.on('requestfailed', (request) => open.delete(request));
        page.on('response', (response) => {
            const request = response.request();
            // The page that asked for the others is gone.
            if (request.isNavigationRequest() && request.frame() === page.mainFrame()) for (const other of open) if (other !== request) open.delete(other);
        });
    });
}

/** A browser whose pages can be waited for: Chromium, or what VF_BROWSER names (`firefox`, `webkit`). */
export async function launch(options) {
    const browser = await engines[process.env.VF_BROWSER ?? 'chromium'].launch(options);
    browser.on('context', follow);
    return browser;
}

/** Let the pages use the clipboard; the other browsers ask nobody, or never give it. */
export async function allowClipboard(context, origin) {
    if (context.browser().browserType().name() === 'chromium') await context.grantPermissions(['clipboard-read', 'clipboard-write'], { origin });
}

/**
 * Wait until the page has done all that was asked of it: every request is
 * answered, what it put off for a moment is done, what moves to its place is
 * there, and what came of it all is on the screen. What shows only then
 * would show to a person; what did not happen by then will not, but for a
 * timer of more than SOON, one set by another timer, and an interval.
 */
export async function settled(page) {
    const requests = asked.get(page);
    const heldBack = () => {
        const all = [...requests.open].filter((request) => held.has(request));
        return { fetched: all.filter((request) => request.resourceType() === 'fetch').length, inAll: all.length };
    };
    for (const since = Date.now(); ;) {
        // Looked at before the page is asked: an answer that comes meanwhile gives it more to do.
        const open = [...requests.open].filter((request) => !held.has(request)).map((request) => `${request.method()} ${request.url()}`);
        const { made } = requests;
        const own = await page.evaluate((back) => window.stillToDo(back), heldBack()).catch((error) => {
            if (!/context was destroyed|navigat/i.test(error.message)) throw error;
            return ['another page opens'];
        });
        const left = [...own, ...open, ...requests.made > made ? ['it asked for something'] : []];
        if (!left.length) return;
        if (Date.now() - since > BUSY_LIMIT) throw new Error(`The page is still busy: ${left.join(', ')}`);
    }
}

/** Open a page, and wait until it has done all it does by itself; its response. */
export async function visit(page, url) {
    const response = await page.goto(url);
    await settled(page);
    return response;
}

/**
 * Hold every answer to `pattern` back; `settled` does not wait for them.
 * `asked` resolves with the first request made; `release` gives the answers,
 * and waits until the page has dealt with them. With `times`, only that many
 * are held, and with `method` those of that method. What `before` makes of the
 * request while it is held, such as the server's answer, is handed to `answer`.
 */
export async function hold(page, pattern, { answer = (route) => route.fallback(), times = Infinity, method, before = async () => undefined } = {}) {
    let arrived;
    let open;
    const asked = new Promise((done) => { arrived = done; });
    const gate = new Promise((done) => { open = done; });
    const given = [];
    const give = async (route) => {
        const made = await before(route);
        arrived(route.request());
        await gate;
        held.delete(route.request());
        await answer(route, made);
    };
    let left = times;
    const handler = (route) => {
        if (left === 0 || (method && route.request().method() !== method)) return route.fallback();
        left--;
        held.add(route.request());
        given.push(give(route));
        return undefined;
    };
    await page.route(pattern, handler);
    return {
        asked,
        release: async () => {
            open();
            await Promise.all(given);
            await settled(page);
            await page.unroute(pattern, handler);
        },
    };
}

/** The server does what it is asked at once, and its answer is held back. */
export const holdAnswer = (page, pattern, options) => hold(page, pattern, { ...options, answer: (route, response) => route.fulfill({ response }), before: (route) => route.fetch() });

/** Read again and again until `accept` takes the value, or it never does; the last value. */
export async function eventually(read, accept = Boolean, limit = LIMIT) {
    let value = await read();
    for (const since = Date.now(); !accept(value) && Date.now() - since < limit;) {
        await pause(30);
        value = await read();
    }
    if (!accept(value)) console.log(`  !     Waited ${limit / 1000} s for nothing: ${accept}`);
    return value;
}

/**
 * Time that is the point itself: something must not happen in it, that the page
 * has no work left for (`settled` is enough where it has), or a hand is held still.
 */
export const nothingFor = (ms) => pause(ms);
