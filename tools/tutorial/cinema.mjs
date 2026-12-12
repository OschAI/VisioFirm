/**
 * Presentation helpers for the recorded tutorials.
 *
 * Playwright records the viewport as-is, which makes for a flat video: the
 * cursor is invisible, clicks are silent, and a 1440p capture shrinks UI text
 * past legibility in an embedded player. These helpers add the three things a
 * screencast needs — a visible pointer, chapter cards, and a push-in on the
 * control being used — by driving CSS on the page itself, so they land in the
 * recording rather than needing a video editor afterwards.
 *
 * Captions are the exception: they are written to a WebVTT file beside the
 * video rather than burned into it, so a viewer can turn them off.
 */

/** Injected once per page: the cursor, the chapter card and the zoom wrapper. */
export async function dressStage(page, { title }) {
    await page.addStyleTag({
        content: `
            /* The push-in. Transforming <body> keeps fixed-position overlays
               inside the frame; transforming <html> would leave them behind. */
            body {
                transform-origin: 50% 50%;
                transition: transform 900ms cubic-bezier(.33, 1, .68, 1);
                will-change: transform;
            }
            /* Transient product chrome that would outstay its moment. */
            .flash-message, #loading-overlay .spinner-text { display: none !important; }
            #vf-cursor {
                position: fixed;
                z-index: 2147483000;
                width: 22px; height: 22px;
                margin: -11px 0 0 -11px;
                border-radius: 50%;
                background: rgba(37, 99, 235, .22);
                border: 2px solid #2563eb;
                box-shadow: 0 2px 10px rgba(15, 23, 42, .35);
                pointer-events: none;
                transition: left 520ms cubic-bezier(.33,1,.68,1),
                            top  520ms cubic-bezier(.33,1,.68,1),
                            transform 180ms ease, opacity 200ms ease;
            }
            #vf-cursor.vf-click { transform: scale(.55); background: rgba(37,99,235,.5); }
            #vf-ripple {
                position: fixed; z-index: 2147482999;
                width: 22px; height: 22px; margin: -11px 0 0 -11px;
                border: 2px solid #2563eb; border-radius: 50%;
                opacity: 0; pointer-events: none;
            }
            @keyframes vf-ripple-out {
                from { transform: scale(1); opacity: .75; }
                to   { transform: scale(3.4); opacity: 0; }
            }
            #vf-ripple.vf-go { animation: vf-ripple-out 620ms ease-out; }

            #vf-chapter {
                position: fixed; inset: 0; z-index: 2147483002;
                display: grid; place-items: center;
                background: linear-gradient(135deg, #0b1220 0%, #111a2e 100%);
                color: #f8fafc; text-align: center;
                opacity: 0; pointer-events: none;
                transition: opacity 420ms ease;
                font-family: 'Inter', system-ui, sans-serif;
            }
            #vf-chapter.vf-on { opacity: 1; }
            #vf-chapter .vf-kicker {
                font-size: 13px; font-weight: 600; letter-spacing: .14em;
                text-transform: uppercase; color: #60a5fa; margin-bottom: 14px;
            }
            #vf-chapter .vf-title { font-size: 42px; font-weight: 650; letter-spacing: -.02em; }
            #vf-chapter .vf-sub { margin-top: 12px; font-size: 18px; color: #94a3b8; }

            /* A ring drawn around a control while it is being explained. */
            #vf-spot {
                position: fixed; z-index: 2147482998;
                border: 2px solid #60a5fa; border-radius: 10px;
                box-shadow: 0 0 0 9999px rgba(2, 6, 23, .46), 0 0 22px rgba(96,165,250,.55);
                opacity: 0; pointer-events: none;
                transition: opacity 260ms ease, left 420ms cubic-bezier(.33,1,.68,1),
                            top 420ms cubic-bezier(.33,1,.68,1),
                            width 420ms ease, height 420ms ease;
            }
            #vf-spot.vf-on { opacity: 1; }

            /* The shortcuts table that closes the tutorial. */
            #vf-keys {
                position: fixed; inset: 0; z-index: 2147483003;
                display: grid; place-items: center;
                background: linear-gradient(135deg, #0b1220 0%, #111a2e 100%);
                color: #e2e8f0; opacity: 0; pointer-events: none;
                transition: opacity 420ms ease;
                font-family: 'Inter', system-ui, sans-serif;
            }
            #vf-keys.vf-on { opacity: 1; }
            #vf-keys h3 {
                margin: 0 0 22px; font-size: 13px; font-weight: 600;
                letter-spacing: .14em; text-transform: uppercase; color: #60a5fa;
                text-align: center;
            }
            #vf-keys .vf-grid {
                display: grid; grid-template-columns: repeat(3, auto);
                gap: 10px 46px;
            }
            #vf-keys .vf-row {
                display: flex; align-items: center; gap: 12px;
                font-size: 17px; justify-content: space-between;
            }
            #vf-keys .vf-combo { display: flex; gap: 5px; align-items: center; }
            #vf-keys kbd {
                font: 600 13px/1 ui-monospace, Menlo, monospace;
                padding: 5px 8px; border-radius: 6px;
                background: #1e293b; border: 1px solid #334155;
                border-bottom-width: 2px; color: #e2e8f0; white-space: nowrap;
            }
            #vf-keys .vf-what { color: #94a3b8; font-size: 15px; }
        `,
    });

    await page.evaluate((heading) => {
        for (const id of ['vf-cursor', 'vf-ripple', 'vf-chapter']) {
            document.getElementById(id)?.remove();
        }
        const make = (id, html = '') => {
            const el = document.createElement('div');
            el.id = id;
            el.innerHTML = html;
            document.body.append(el);
            return el;
        };
        make('vf-ripple');
        const cursor = make('vf-cursor');
        cursor.style.left = '50%';
        cursor.style.top = '60%';
        make('vf-spot');
        make('vf-keys');
        make('vf-chapter', `<div><div class="vf-kicker">VisioFirm</div>
            <div class="vf-title">${heading}</div></div>`);
    }, title);
}

const wait = (page, ms) => page.waitForTimeout(ms);

/**
 * Timed text for one recording: the captions, and the chapters.
 *
 * Times are from when the page was opened, which is when Playwright starts
 * its video, so they line up with the recording to within a frame or two.
 */
const tracks = new WeakMap();

/** Start timing a page's text; call as soon as the page exists. */
export function startTracks(page) {
    tracks.set(page, { started: Date.now(), captions: [], chapters: [], open: null });
}

function now(page) {
    const track = tracks.get(page);
    return track ? (Date.now() - track.started) / 1000 : 0;
}

function closeCaption(page) {
    const track = tracks.get(page);
    if (!track?.open) return;
    track.captions.push({ ...track.open, end: now(page) });
    track.open = null;
}

const stamp = (seconds) => {
    const ms = Math.max(0, Math.round(seconds * 1000));
    const pad = (n, w = 2) => String(n).padStart(w, '0');
    return `${pad(Math.floor(ms / 3600000))}:${pad(Math.floor(ms / 60000) % 60)}:`
        + `${pad(Math.floor(ms / 1000) % 60)}.${pad(ms % 1000, 3)}`;
};

const vtt = (cues) => 'WEBVTT\n\n' + cues
    .filter((cue) => cue.end > cue.start)
    .map((cue) => `${stamp(cue.start)} --> ${stamp(cue.end)}\n${cue.text}\n`)
    .join('\n');

/**
 * The page's captions and chapters as WebVTT, and stop timing it.
 * ``chapters`` is null for a recording with fewer than two: a list of one
 * chapter is no help to navigate by.
 */
export function finishTracks(page) {
    closeCaption(page);
    const track = tracks.get(page);
    tracks.delete(page);
    if (!track) return { captions: null, chapters: null };
    const end = (Date.now() - track.started) / 1000;
    const chapters = track.chapters.map((cue, index) =>
        ({ ...cue, end: track.chapters[index + 1]?.start ?? end }));
    return {
        captions: track.captions.length ? vtt(track.captions) : null,
        chapters: chapters.length > 1 ? vtt(chapters) : null,
    };
}

/** A full-frame chapter card. */
export async function chapter(page, kicker, title, subtitle = '', hold = 2000) {
    tracks.get(page)?.chapters.push({ start: now(page), text: title });
    await page.evaluate(([k, t, s]) => {
        const el = document.getElementById('vf-chapter');
        if (!el) return;
        el.innerHTML = `<div><div class="vf-kicker">${k}</div>
            <div class="vf-title">${t}</div>
            ${s ? `<div class="vf-sub">${s}</div>` : ''}</div>`;
        el.classList.add('vf-on');
    }, [kicker, title, subtitle]);
    await wait(page, hold);
    await page.evaluate(() => document.getElementById('vf-chapter')?.classList.remove('vf-on'));
    await wait(page, 450);
}

/**
 * Caption what happens next, until the next caption; null ends it.
 *
 * Markup is for emphasis only and is dropped, apart from <b>, which WebVTT
 * has too.
 */
export async function say(page, text, hold = 0) {
    closeCaption(page);
    const track = tracks.get(page);
    if (track && text !== null) {
        track.open = { start: now(page), text: text.replace(/<(?!\/?b>)[^>]*>/g, '') };
    }
    if (hold) await wait(page, hold);
}

/**
 * Push in on a point, the way a screencast does before a click.
 *
 * The origin is the point of interest, so the control being used stays put
 * while everything around it grows.
 *
 * NEVER push in before clicking or dragging on the annotation canvas. The
 * canvas maps a pointer event with `clientX - rect.left`, and `rect` is the
 * *transformed* rect while the canvas's own pixel space is not scaled -- so
 * under a 1.35x push-in every canvas click lands 1.35x away from where it
 * looks like it landed. Buttons and form controls are fine; the canvas is not.
 */
export async function zoomTo(page, x, y, scale = 1.55) {
    await page.evaluate(([px, py, s]) => {
        const body = document.body;
        body.style.transformOrigin = `${px}px ${py}px`;
        body.style.transform = `scale(${s})`;
    }, [x, y, scale]);
    await wait(page, 950);
}

export async function zoomOut(page) {
    await page.evaluate(() => { document.body.style.transform = 'none'; });
    await wait(page, 950);
}

/**
 * Where a point in the *image* lands on screen.
 *
 * Everything the annotator draws is in image pixels -- that is what the COCO
 * ground truth is in, and what gets saved -- but the mouse works in page
 * pixels, and between them sit the canvas offset and whatever zoom the
 * viewport is at. Asking the page's own `toCanvasCoords` is the only way to
 * get this right at every zoom; guessing at fractions of the canvas is how
 * earlier takes ended up drawing boxes around empty road.
 */
export async function imagePoint(page, x, y) {
    return page.evaluate(async ([ix, iy]) => {
        const { toCanvasCoords } = await import('/static/js/annotationCore.js');
        const rect = document.getElementById('labeling-canvas').getBoundingClientRect();
        const point = toCanvasCoords(ix, iy);
        return { x: rect.left + point.x, y: rect.top + point.y };
    }, [x, y]);
}

/** Drag out one box, given its place in the image. Inset a little, the way a
 *  person drawing by hand would stop just inside the object. */
export async function drawBox(page, target, { inset = 0.04 } = {}) {
    const padX = target.width * inset;
    const padY = target.height * inset;
    const from = await imagePoint(page, target.x + padX, target.y + padY);
    const to = await imagePoint(page, target.x + target.width - padX,
                                target.y + target.height - padY);
    await drag(page, from, to, { steps: 30 });
}

/** Ring a control while the caption talks about it. Pass null to clear. */
export async function spotlight(page, target, { pad = 8 } = {}) {
    if (target === null) {
        await page.evaluate(() => document.getElementById('vf-spot')?.classList.remove('vf-on'));
        return;
    }
    const locator = typeof target === 'string' ? page.locator(target) : target;
    const box = await locator.boundingBox();
    if (!box) return;
    await page.evaluate(([b, p]) => {
        const el = document.getElementById('vf-spot');
        if (!el) return;
        el.style.left = `${b.x - p}px`;
        el.style.top = `${b.y - p}px`;
        el.style.width = `${b.width + p * 2}px`;
        el.style.height = `${b.height + p * 2}px`;
        el.classList.add('vf-on');
    }, [box, pad]);
    await wait(page, 420);
}

/** Where the cursor should go for a locator, in page coordinates. */
async function centreOf(locator) {
    const box = await locator.boundingBox();
    if (!box) throw new Error('element has no box; it is probably hidden');
    return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

/** Glide the fake cursor somewhere, so the viewer can follow it. */
export async function moveTo(page, x, y) {
    await page.evaluate(([px, py]) => {
        const c = document.getElementById('vf-cursor');
        if (!c) return;
        c.style.left = `${px}px`;
        c.style.top = `${py}px`;
    }, [x, y]);
    await page.mouse.move(x, y);
    await wait(page, 560);
}

/** Move, ripple, then really click. */
export async function click(page, target, { settle = 700 } = {}) {
    const locator = typeof target === 'string' ? page.locator(target) : target;
    const { x, y } = await centreOf(locator);
    await moveTo(page, x, y);
    await page.evaluate(([px, py]) => {
        const cursor = document.getElementById('vf-cursor');
        const ripple = document.getElementById('vf-ripple');
        if (!cursor || !ripple) return;
        cursor.classList.add('vf-click');
        ripple.style.left = `${px}px`;
        ripple.style.top = `${py}px`;
        ripple.classList.remove('vf-go');
        void ripple.offsetWidth;
        ripple.classList.add('vf-go');
        setTimeout(() => cursor.classList.remove('vf-click'), 190);
    }, [x, y]);
    await wait(page, 200);
    await locator.click({ force: true });
    await wait(page, settle);
}

/** Click with a push-in first and a pull-out after: the tutorial idiom. */
export async function clickZoomed(page, target, { scale = 1.5, settle = 800 } = {}) {
    const locator = typeof target === 'string' ? page.locator(target) : target;
    const { x, y } = await centreOf(locator);
    await moveTo(page, x, y);
    await zoomTo(page, x, y, scale);
    await click(page, locator, { settle });
    await zoomOut(page);
}

/** Type into a field at a human pace, with the cursor parked on it. */
export async function type(page, selector, text, { delay = 55 } = {}) {
    const locator = page.locator(selector);
    const { x, y } = await centreOf(locator);
    await moveTo(page, x, y);
    await locator.click({ force: true });
    await locator.fill('');
    await locator.type(text, { delay });
    await wait(page, 450);
}

/** Drag, with the cursor following the whole way. */
export async function drag(page, from, to, { steps = 26 } = {}) {
    await moveTo(page, from.x, from.y);
    await page.mouse.down();
    for (let i = 1; i <= steps; i++) {
        const x = from.x + (to.x - from.x) * (i / steps);
        const y = from.y + (to.y - from.y) * (i / steps);
        await page.evaluate(([px, py]) => {
            const c = document.getElementById('vf-cursor');
            if (!c) return;
            c.style.transition = 'none';
            c.style.left = `${px}px`;
            c.style.top = `${py}px`;
        }, [x, y]);
        await page.mouse.move(x, y);
        await wait(page, 18);
    }
    await page.mouse.up();
    await page.evaluate(() => {
        const c = document.getElementById('vf-cursor');
        if (c) c.style.transition = '';
    });
    await wait(page, 500);
}

/**
 * The shortcuts table that closes the tutorial.
 *
 * Read off the page rather than retyped, so it cannot drift from what the
 * product actually binds: the sidebar is built by `shortcutsHelp.ts`, and
 * this reuses its markup rather than a second copy of the list.
 */
export async function shortcutsCard(page, hold = 5000) {
    await page.evaluate(() => {
        const rows = [...document.querySelectorAll('.shortcuts-list .shortcut-item')]
            .map((item) => ({
                keys: [...item.querySelectorAll('.shortcut-key')].map((k) => {
                    const icon = k.querySelector('i');
                    if (!icon) return k.textContent.trim();
                    const name = [...icon.classList].find((c) => c.startsWith('fa-'));
                    return ({
                        'fa-cogs': 'Ctrl', 'fa-arrow-up': 'Shift', 'fa-exchange-alt': 'Alt',
                        'fa-mouse-pointer': 'Click', 'fa-hand-pointer': 'Right-click',
                        'fa-scroll': 'Wheel', 'fa-arrow-left': '\u2190',
                        'fa-arrow-right': '\u2192', 'fa-arrow-down': '\u2193',
                    })[name] ?? k.textContent.trim();
                }),
                what: item.querySelector('.shortcut-desc')?.textContent.trim() ?? '',
            }))
            .filter((row) => row.keys.length && row.what);

        const el = document.getElementById('vf-keys');
        if (!el) return;
        el.innerHTML = `<div><h3>Keyboard &amp; mouse</h3><div class="vf-grid">${
            rows.map((row) => `<div class="vf-row"><span class="vf-combo">${
                row.keys.map((k) => `<kbd>${k}</kbd>`).join('<span>+</span>')
            }</span><span class="vf-what">${row.what}</span></div>`).join('')
        }</div></div>`;
        el.classList.add('vf-on');
    });
    await wait(page, hold);
    await page.evaluate(() => document.getElementById('vf-keys')?.classList.remove('vf-on'));
    await wait(page, 400);
}

export { wait };
