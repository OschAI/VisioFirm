/**
 * Presentation helpers for the recorded tutorials.
 *
 * Playwright records the viewport as-is, which makes for a flat video: the
 * cursor is invisible, clicks are silent, and a 1440p capture shrinks UI text
 * past legibility in an embedded player. These helpers add the three things a
 * screencast needs — a visible pointer, a caption track, and a push-in on the
 * control being used — by driving CSS on the page itself, so everything lands
 * in the recording rather than needing a video editor afterwards.
 */

/** Injected once per page: the cursor, the caption bar and the zoom wrapper. */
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

            #vf-caption {
                position: fixed; left: 50%; bottom: 36px; z-index: 2147483001;
                transform: translateX(-50%) translateY(14px);
                max-width: min(900px, 76vw);
                padding: 13px 26px;
                font: 500 19px/1.45 'Inter', system-ui, sans-serif;
                color: #f8fafc; text-align: center;
                background: rgba(15, 23, 42, .93);
                border: 1px solid rgba(148, 163, 184, .28);
                border-radius: 12px;
                box-shadow: 0 18px 50px rgba(2, 6, 23, .5);
                opacity: 0; pointer-events: none;
                transition: opacity 320ms ease, transform 320ms ease;
                backdrop-filter: blur(6px);
            }
            #vf-caption.vf-on { opacity: 1; transform: translateX(-50%) translateY(0); }
            #vf-caption b { color: #93c5fd; font-weight: 600; }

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
        `,
    });

    await page.evaluate((heading) => {
        for (const id of ['vf-cursor', 'vf-ripple', 'vf-caption', 'vf-chapter']) {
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
        make('vf-caption');
        make('vf-chapter', `<div><div class="vf-kicker">VisioFirm</div>
            <div class="vf-title">${heading}</div></div>`);
    }, title);
}

const wait = (page, ms) => page.waitForTimeout(ms);

/** A full-frame chapter card. */
export async function chapter(page, kicker, title, subtitle = '', hold = 2000) {
    await page.evaluate(([k, t, s]) => {
        const el = document.getElementById('vf-chapter');
        el.innerHTML = `<div><div class="vf-kicker">${k}</div>
            <div class="vf-title">${t}</div>
            ${s ? `<div class="vf-sub">${s}</div>` : ''}</div>`;
        el.classList.add('vf-on');
    }, [kicker, title, subtitle]);
    await wait(page, hold);
    await page.evaluate(() => document.getElementById('vf-chapter').classList.remove('vf-on'));
    await wait(page, 450);
}

/** Show a caption. Pass null to clear it. */
export async function say(page, text, hold = 0) {
    await page.evaluate((value) => {
        const el = document.getElementById('vf-caption');
        if (value === null) { el.classList.remove('vf-on'); return; }
        el.innerHTML = value;
        el.classList.add('vf-on');
    }, text);
    if (hold) await wait(page, hold);
}

/**
 * Push in on a point, the way a screencast does before a click.
 *
 * The origin is the point of interest, so the control being used stays put
 * while everything around it grows.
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
            c.style.transition = 'none';
            c.style.left = `${px}px`;
            c.style.top = `${py}px`;
        }, [x, y]);
        await page.mouse.move(x, y);
        await wait(page, 18);
    }
    await page.mouse.up();
    await page.evaluate(() => {
        document.getElementById('vf-cursor').style.transition = '';
    });
    await wait(page, 500);
}

export { wait };
