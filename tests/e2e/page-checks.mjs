/**
 * What a11y.mjs checks on every screen: its layout, axe, the contrast in the dark theme, and a visible focus.
 *
 * VF_SHOTS names a folder for screenshots; VF_SIZES (1280x720,1440x900...) the
 * windows to check, a laptop's and a phone's by default; VF_ONLY a part of a screen's name.
 */
import { mkdirSync } from 'node:fs';
import AxeBuilder from '@axe-core/playwright';
import { BASE, step } from './keyboard-lib.mjs';
import { settled, visit } from './waits.mjs';

const SHOTS = process.env.VF_SHOTS;
const ONLY = process.env.VF_ONLY;
const SIZES = (process.env.VF_SIZES ?? '1280x720,360x844').split(',').map((size) => size.split('x').map(Number));
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

/** What floats over the page for now: a menu, a panel, a list, the assistant. */
const FLOATS = ':popover-open, .sidebar.open, .vf-popover__panel, .menu-dropdown, .vf-float, #vf-assistant';

/** What is wrong with the page as it stands, as short texts. */
function layoutFaults(floats) {
    const faults = [];
    const name = (el) => `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ''}${[...el.classList].slice(0, 2).map((c) => `.${c}`).join('')}`
        + ` "${(el.getAttribute('aria-label') ?? el.innerText ?? '').trim().replace(/\s+/g, ' ').slice(0, 30)}"`;
    const modal = [...document.querySelectorAll('dialog:modal, .modal')].filter((m) => m.checkVisibility()).at(-1);
    const open = [...document.querySelectorAll(floats)]
        .filter((panel) => panel.checkVisibility()).at(-1);
    const root = modal ?? document.body;
    const overflow = document.documentElement.scrollWidth - window.innerWidth;
    if (overflow > 0) faults.push(`the page scrolls sideways by ${overflow}px`);
    const seen = (el) => el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
    // A page or a dialog scrolls down; what is wider has a box of its own to scroll in.
    for (const el of [document.querySelector('main'), ...document.querySelectorAll('main > :not(.vf-sr-only), dialog:modal, .modal-content')]) {
        if (!el?.checkVisibility()) continue;
        const wider = el.scrollWidth - el.clientWidth;
        if (wider > 1 && getComputedStyle(el).overflowX !== 'visible') {
            const over = [...el.querySelectorAll('*')].filter((one) => one.getBoundingClientRect().right > innerWidth + 1 && seen(one)
                && !one.parentElement.closest('.vf-table-wrap, .adm-table, pre'));
            faults.push(`${name(el)} is wider than its place by ${wider}px: ${over.slice(0, 3).map(name).join(' > ')} ... ${over.length ? name(over.at(-1)) : ''}`);
        }
        const right = Math.round(el.getBoundingClientRect().right - innerWidth);
        if (right > 1) faults.push(`${name(el)} leaves the window by ${right}px`);
    }
    // A menu or a panel that is open is whole, or scrolls.
    for (const el of open ? [open] : []) {
        const box = el.getBoundingClientRect();
        if (box.bottom > innerHeight + 1 || box.top < -1 || box.right > innerWidth + 1 || box.left < -1) faults.push(`open and cut by the window: ${name(el)}`);
    }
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
        // A phone has no room beside a note, which can be dismissed.
        if (innerWidth < 640 && top?.closest('.vf-tray')) continue;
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

/** Whether a control only looks small because of what is open over it for now: its own size is checked while nothing is. */
const isCovered = (page, target) => page.evaluate(([floats, selector]) => {
    const open = [...document.querySelectorAll(floats)].filter((panel) => panel.checkVisibility()).at(-1);
    return open !== undefined && !open.contains(document.querySelector(selector));
}, [FLOATS, target]);

/** What axe finds, as one text; empty for nothing. */
async function axeFaults(page, axe) {
    const { violations } = await axe.analyze();
    for (const v of violations) {
        if (v.id !== 'target-size') continue;
        const covered = await Promise.all(v.nodes.map((n) => isCovered(page, n.target[0])));
        v.nodes = v.nodes.filter((_, i) => !covered[i]);
    }
    return violations.filter((v) => v.impact !== 'minor' && v.nodes.length).map((v) =>
        `\n        ${v.impact} ${v.id}: ${v.nodes.slice(0, 6).map((n) => n.target.join(' ')).join(', ')}${v.nodes.length > 6 ? ` +${v.nodes.length - 6}` : ''}`
        + (v.id === 'color-contrast' ? ` (${/contrast of [\d.]+ \([^)]*\)/.exec(v.nodes[0].failureSummary ?? '')?.[0] ?? ''})` : '')).join('');
}

/** The page's texts in the dark theme, which the page has for as long as this takes. */
async function darkFaults(page, name) {
    const turn = (theme) => page.evaluate(async (next) => {
        document.documentElement.dataset.theme = next;
        await new Promise(requestAnimationFrame);
        for (const animation of document.getAnimations()) if (animation instanceof CSSTransition) animation.finish();
    }, theme);
    await turn('dark');
    if (SHOTS) await page.screenshot({ timeout: 120_000, path: `${SHOTS}/${name.replace(/[^\w]+/g, '-')}-dark.png` });
    const faults = await axeFaults(page, new AxeBuilder({ page }).withRules(['color-contrast']));
    await turn('light');
    return faults;
}

async function check(page, name) {
    for (const [width, height] of SIZES) {
        await page.setViewportSize({ width, height });
        await page.mouse.move(2, height - 2);
        await settled(page);
        const at = `${name} at ${width}x${height}`;
        if (SHOTS) await page.screenshot({ timeout: 120_000, path: `${SHOTS}/${name.replace(/[^\w]+/g, '-')}-${width}.png` });
        const faults = [...new Set(await page.evaluate(layoutFaults, FLOATS))];
        const shown = faults.length > 10 ? [...faults.slice(0, 10), `and ${faults.length - 10} more`] : faults;
        step(`layout: ${at}`, faults.length === 0, `\n        ${shown.join('\n        ')}`);
    }
    const found = await axeFaults(page, new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice']));
    step(`axe: ${name}`, !found, found);
    const dark = await darkFaults(page, name);
    step(`dark: ${name}`, !dark, dark);
    const plain = await unfocusable(page);
    step(`focus shows: ${name}`, plain.length === 0, plain.slice(0, 12).join(', '));
}

/** Open each screen on a page of its own state and check it; one that fails to open does not stop the rest. */
export async function walk(page, screens) {
    for (const [name, path, ...open] of screens) {
        if (ONLY && !name.includes(ONLY)) continue;
        try {
            await page.setViewportSize({ width: SIZES[0][0], height: SIZES[0][1] });
            if (path) await visit(page, `${BASE}${path}`);
            for (const act of open) await (typeof act === 'string' ? page.locator(act).first().click() : act(page));
            await check(page, name);
        } catch (error) {
            step(`opens: ${name}`, false, error.message.split('\n').slice(0, 3).join(' | '));
        }
    }
}
