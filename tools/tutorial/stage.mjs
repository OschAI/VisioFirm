/**
 * What a chapter can do on its page, with the pointer, captions and push-ins of cinema.mjs.
 *
 * - The page opens signed in: `as(who)` changes who sits at it, off camera.
 * - Things are found as a person finds them, by role and name: `button()`, `link()`, `field()`.
 * - A caption stays until it can be read: the next one waits for it. `hold()` is for the viewer too.
 *   In a dry run both take no time, so nothing may depend on them: `sees()` and `until()` wait for what happens.
 * - A long wait, as for a model, is cut out of the film.
 * - An error in the page, or a refused request that the chapter did not announce in `refused`, fails it.
 */
import * as cinema from './cinema.mjs';
import { picturesOf } from './credits.mjs';

export const SIZE = { width: 1280, height: 720 };
export const PASSWORD = 'demo-pass';
const LETTER = 55; // milliseconds to read one, as trim_idle.py counts
const LIMIT = 20_000;
const LONG = 1.6; // seconds of a wait that a viewer sees

/** Until `check` gives something. */
export async function until(what, check, limit = LIMIT) {
    for (const since = Date.now(); Date.now() - since < limit;) {
        const found = await check();
        if (found) return found;
        await new Promise((done) => { setTimeout(done, 100); });
    }
    throw new Error(`It never happened: ${what}`);
}

/** A name as it is read: all of it, whatever icon stands before it. */
const whole = (name) => typeof name === 'string' ? new RegExp(`^[^\\p{L}\\p{N}]*${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*$`, 'u') : name;

export class Stage {
    constructor(page, seed, { refused = [], title }) {
        Object.assign(this, { page, seed, title, problems: [], pictures: new Set(), cuts: [], started: Date.now(), reading: 0, cursor: null, begins: 0, clapped: 0, poster: 1 });
        cinema.startTracks(page);
        page.setDefaultTimeout(LIMIT);
        page.on('pageerror', (error) => this.problems.push(error.message));
        page.on('console', (message) => {
            if (message.type() === 'error' && !message.text().startsWith('Failed to load resource')) this.problems.push(message.text());
        });
        page.on('request', (asked) => {
            if (asked.url().startsWith('http')) picturesOf(asked.url(), seed.names).forEach((one) => this.pictures.add(one));
        });
        page.on('response', (answer) => {
            if (answer.status() < 400 || !answer.url().startsWith(seed.base)) return;
            const line = `${answer.status()} ${answer.request().method()} ${new URL(answer.url()).pathname}`;
            if (!refused.some((pattern) => pattern.test(line))) this.problems.push(line);
        });
    }

    get base() { return this.seed.base; }

    get seconds() { return (Date.now() - this.started) / 1000; }

    // ------------------------------------------------------------------ finding

    locate(target) { return typeof target === 'string' ? this.page.locator(target).first() : target; }

    #role(role, name, within) {
        const part = within ? this.locate(within) : this.page;
        return part.getByRole(role, { name: whole(name) }).filter({ visible: true }).first();
    }

    button(name, within) { return this.#role('button', name, within); }

    link(name, within) { return this.#role('link', name, within); }

    field(name, within) { return (within ? this.locate(within) : this.page).getByLabel(whole(name)).filter({ visible: true }).first(); }

    item(name, within) { return this.#role('menuitem', name, within); }

    dialog() { return this.page.locator('dialog[open], [role="dialog"]').filter({ visible: true }).last(); }

    // ------------------------------------------------------------------ off camera

    /** Ask the API as somebody. */
    async api(who, method, path, body) {
        const answer = await fetch(`${this.seed.base}/api/v1${path}`, {
            method, headers: { Authorization: `Bearer ${this.seed.keys[who]}`, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body),
        });
        if (!answer.ok) throw new Error(`${who} ${method} ${path}: ${answer.status} ${await answer.text()}`);
        return answer.status === 204 ? null : answer.json();
    }

    /** From here on `who` is signed in. */
    async as(who) {
        const context = await this.page.context().browser().newContext();
        const answer = await context.request.post(`${this.base}/auth/login`, { form: { identifier: who, password: PASSWORD } });
        if (!answer.ok()) throw new Error(`${who} cannot sign in: ${answer.status()}`);
        await this.page.context().clearCookies();
        await this.page.context().addCookies(await context.cookies());
        await context.close();
    }

    // ------------------------------------------------------------------ pages

    async open(path, ready) {
        await this.#shortened(async () => {
            await this.page.goto(`${this.base}${path}`);
            await this.#settle(ready);
        });
    }

    /** Click what opens another page. */
    async follow(target, ready) {
        await Promise.all([this.page.waitForEvent('framenavigated'), this.click(target, { settle: 0 })]);
        await this.#shortened(() => this.#settle(ready));
    }

    async #settle(ready) {
        await this.page.waitForLoadState('domcontentloaded');
        await this.page.evaluate(() => document.fonts.ready);
        if (ready) await this.sees(ready);
        await this.dress();
    }

    /** Put the pointer back where it was: a new page has none. */
    async dress() {
        await cinema.dressStage(this.page, { title: this.title });
        await this.page.addStyleTag({ content: '#vf-cursor.vf-still { transition: none !important; }'
            + ' #vf-cursor[popover], #vf-ripple[popover] { display: block; padding: 0; overflow: visible; box-sizing: border-box; right: auto; bottom: auto; }'
            + ' #vf-ripple[popover] { background: none; }' });
        await this.page.evaluate((at) => {
            // Beside the body, not in it: a push-in or a narrow page would move the pointer.
            for (const id of ['vf-ripple', 'vf-cursor', 'vf-spot', 'vf-chapter']) document.documentElement.append(document.getElementById(id));
            const cursor = document.getElementById('vf-cursor');
            cursor.classList.add('vf-still');
            if (at) Object.assign(cursor.style, { left: `${at.x}px`, top: `${at.y}px` });
            requestAnimationFrame(() => requestAnimationFrame(() => cursor.classList.remove('vf-still')));
        }, this.cursor);
    }

    /** The card that opens the film. The page under it is ready, so what follows starts at once. */
    async card(subtitle) {
        await this.page.mouse.move(SIZE.width / 2, 1); // off anything that would show a tip over the card
        await this.#clap();
        this.begins = this.seconds + 0.5; // when the card has faded in
        this.cuts = [];
        await cinema.chapter(this.page, 'VisioFirm', this.title, subtitle, 2200);
    }

    /** A green screen, cut out of the film: a recording starts when the page first draws, and this says how late that was. */
    async #clap() {
        const seen = await this.page.evaluate(() => new Promise((shown) => {
            const board = document.createElement('div');
            Object.assign(board.style, { position: 'fixed', inset: 0, zIndex: 2147483647, background: '#0f0' });
            document.documentElement.append(board);
            requestAnimationFrame(() => requestAnimationFrame(() => {
                shown(Date.now());
                setTimeout(() => board.remove(), 500);
            }));
        }));
        this.clapped = (seen - this.started) / 1000;
        await this.page.waitForTimeout(700);
    }

    // ------------------------------------------------------------------ for the viewer

    hold(ms) { return cinema.wait(this.page, ms); }

    async read() { await this.hold(Math.max(0, this.reading - Date.now())); }

    /** Caption what comes next; the viewer has read part of it when the pointer moves, or `all` of it. */
    async say(text, { lead = 1000, all = false } = {}) {
        await this.read();
        await cinema.say(this.page, text);
        const needs = Math.max(2000, text.replace(/<[^>]+>/g, '').length * LETTER);
        this.reading = Date.now() + needs;
        await this.hold(all ? needs : Math.min(lead, needs));
    }

    async spot(target, ms = 1500, options) {
        const locator = await this.sees(target);
        await cinema.spotlight(this.page, locator, options);
        await this.hold(ms);
        await cinema.spotlight(this.page, null);
        await this.hold(250);
    }

    /** This moment is the picture shown before the film plays. */
    still() { this.poster = this.seconds; }

    async end() {
        await this.read();
        await this.hold(500);
        await cinema.say(this.page, null);
    }

    // ------------------------------------------------------------------ waiting

    async sees(target, limit = LIMIT) {
        const locator = target instanceof RegExp ? this.page.getByText(target).filter({ visible: true }).first() : this.locate(target);
        await locator.waitFor({ timeout: limit });
        return locator;
    }

    async gone(target, limit = LIMIT) { await this.locate(target).waitFor({ state: 'hidden', timeout: limit }); }

    /** Until something that takes its time has happened, such as a model's work. */
    takes(what, check, limit = 300_000) { return this.#shortened(() => until(what, check, limit)); }

    /** What takes longer than a viewer wants to see is cut in the middle. */
    async #shortened(act) {
        const from = this.seconds;
        const found = await act();
        const to = this.seconds;
        if (to - from > LONG) {
            this.cuts.push([from + LONG / 2, to - LONG / 4]);
            this.reading += (to - from - 0.75 * LONG) * 1000;
        }
        return found;
    }

    // ------------------------------------------------------------------ hands

    async click(target, { settle = 450 } = {}) {
        const locator = this.locate(target);
        await locator.scrollIntoViewIfNeeded();
        await until('it can be clicked', () => locator.isEnabled());
        await this.#at(locator);
        await cinema.click(this.page, locator, { settle });
    }

    async #at(locator) {
        const box = await locator.boundingBox();
        this.cursor = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
        await this.#raise();
    }

    /** Keep the pointer above dialogs and menus, which the browser draws over everything else. */
    #raise() {
        return this.page.evaluate(() => {
            if (!document.querySelector('dialog:modal, :popover-open:not([id^="vf-"])')) return;
            for (const id of ['vf-ripple', 'vf-cursor']) {
                const part = document.getElementById(id);
                if (!part) continue;
                part.popover = 'manual';
                if (part.matches(':popover-open')) part.hidePopover();
                part.showPopover();
            }
        });
    }

    /** Off camera: the messages at the edge of the page go, those that are still there. */
    async quiet() {
        await this.page.locator('.vf-note__x').evaluateAll((all) => { for (const one of all) one.click(); });
        await this.hold(300);
    }

    async type(target, text, { delay = 45 } = {}) {
        const locator = this.locate(target);
        await this.click(locator, { settle: 150 });
        await locator.fill('');
        await locator.pressSequentially(text, { delay: cinema.paced(delay) });
        await this.hold(350);
    }

    /** Choose in a menu of VisioFirm's own. */
    async pick(target, text) {
        await this.click(target, { settle: 350 });
        await this.click(this.page.getByRole('option', { name: whole(text) }).filter({ visible: true }).first());
    }

    /** Set a slider by clicking its track. */
    async slide(target, share) {
        const box = await (await this.sees(target)).boundingBox();
        await this.press({ x: box.x + box.width * share, y: box.y + box.height / 2 });
        await this.hold(700);
    }

    async key(...keys) {
        for (const key of keys) {
            await this.page.keyboard.press(key);
            await this.hold(700);
        }
    }

    async move(point) {
        this.cursor = point;
        await this.#raise();
        await cinema.moveTo(this.page, point.x, point.y);
    }

    /** Click at a point of the page. */
    async press(point) {
        await this.move(point);
        await this.page.mouse.click(point.x, point.y);
        await this.hold(400);
    }

    async drag(from, to, steps = 30) {
        await this.move(from);
        await cinema.drag(this.page, from, to, { steps });
        this.cursor = to;
    }

    /** Scroll so that this is in the middle, as a wheel would. */
    async scroll(target) {
        const locator = await this.sees(target);
        await locator.evaluate((one, behavior) => one.scrollIntoView({ behavior, block: 'center' }), cinema.paced(1) ? 'smooth' : 'instant');
        await this.hold(900);
    }
}
