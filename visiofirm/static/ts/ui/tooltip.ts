/**
 * One tooltip for the whole product, on any element with `data-tip`.
 *
 * Unlike `title=` (and the CSS-only `data-vf-tip` it replaces) it shows on
 * keyboard focus as well as on hover, flips to the other side at a screen
 * edge, carries a shortcut, and is read out as the element's description:
 *
 *     <button data-tip="Rectangle" data-tip-kbd="ctrl+r" data-tip-side="left">
 *     <span data-tip-title="Agreement 62%" data-tip="Ada and Ben disagree on 2 of 7 objects">
 *
 * One delegated set of listeners serves every page; the module loads from
 * base.html.
 */
import { keyCaps } from './keyCaps.js';
import { placeNear, type Side } from './place.js';

const SHOW_DELAY_MS = 400;
// Moving from one tipped control to the next shows the next at once.
const WARM_MS = 600;
const TIPPED = '[data-tip]';

let bubble: HTMLElement | null = null;
let owner: HTMLElement | null = null;
let showTimer = 0;
let hiddenAt = 0;
const watcher = new MutationObserver(() => { if (owner) render(owner); });

function theBubble(): HTMLElement {
    if (!bubble) {
        bubble = document.createElement('div');
        bubble.id = 'vf-tip';
        bubble.className = 'vf-tip';
        bubble.setAttribute('role', 'tooltip');
        bubble.popover = 'manual';
        document.body.append(bubble);
    }
    return bubble;
}

function render(target: HTMLElement): void {
    const tip = theBubble();
    const { tip: text = '', tipKbd: kbd, tipTitle: title } = target.dataset;
    tip.classList.toggle('vf-tip--rich', Boolean(title));
    if (title) {
        const heading = document.createElement('b');
        heading.textContent = title;
        const body = document.createElement('span');
        body.textContent = text;
        tip.replaceChildren(heading, body);
    } else {
        tip.replaceChildren(text);
        if (kbd) tip.append(keyCaps(kbd));
    }
    placeNear(tip, target, (target.dataset.tipSide as Side | undefined) ?? 'top', 8);
}

function describe(target: HTMLElement, on: boolean): void {
    const ids = (target.getAttribute('aria-describedby') ?? '').split(/\s+/).filter((id) => id && id !== 'vf-tip');
    // A tip that only repeats the control's name would be read twice.
    if (on && target.getAttribute('aria-label') !== target.dataset.tip) ids.push('vf-tip');
    if (ids.length) target.setAttribute('aria-describedby', ids.join(' '));
    else target.removeAttribute('aria-describedby');
}

function show(target: HTMLElement): void {
    if (!target.isConnected || !target.dataset.tip) return;
    if (owner && owner !== target) hideTip();
    owner = target;
    const tip = theBubble();
    if (!tip.matches(':popover-open')) {
        try {
            tip.showPopover();
        } catch {
            // Focus can land on a tipped control while another popover is
            // still opening (the one it returned from closing), and a popover
            // cannot open then: try again once that is over.
            requestAnimationFrame(() => { if (owner === target) show(target); });
            return;
        }
    }
    render(target);
    describe(target, true);
    watcher.observe(target, { attributes: true, attributeFilter: ['data-tip', 'data-tip-kbd', 'data-tip-title'] });
}

/** Take the tooltip down, wherever it is. */
function hideTip(): void {
    window.clearTimeout(showTimer);
    if (!owner) return;
    watcher.disconnect();
    describe(owner, false);
    owner = null;
    hiddenAt = performance.now();
    if (bubble?.matches(':popover-open')) bubble.hidePopover();
}

/** Set what an element's tooltip says, and the key it shows (`ctrl+z`); an empty text removes it. */
export function setTip(element: HTMLElement, text: string, kbd?: string): void {
    if (text) element.dataset.tip = text;
    else delete element.dataset.tip;
    if (kbd) element.dataset.tipKbd = kbd;
    else delete element.dataset.tipKbd;
    if (owner === element && !text) hideTip();
}

const tipped = (target: EventTarget | null): HTMLElement | null =>
    target instanceof Element ? target.closest<HTMLElement>(TIPPED) : null;

document.addEventListener('pointerover', (event) => {
    const target = tipped(event.target);
    if (!target || target === owner) return;
    window.clearTimeout(showTimer);
    const warm = owner !== null || performance.now() - hiddenAt < WARM_MS;
    if (warm) show(target);
    else showTimer = window.setTimeout(() => show(target), SHOW_DELAY_MS);
});
document.addEventListener('pointerout', (event) => {
    const target = tipped(event.target);
    if (!target) return;
    if (event.relatedTarget instanceof Node && target.contains(event.relatedTarget)) return;
    if (target === owner) hideTip();
    else window.clearTimeout(showTimer);
});
document.addEventListener('focusin', (event) => {
    const target = tipped(event.target);
    // Focus from the keyboard only: a click already showed it on hover.
    if (target && target === event.target && target.matches(':focus-visible')) show(target);
});
document.addEventListener('focusout', (event) => { if (tipped(event.target) === owner) hideTip(); });
document.addEventListener('pointerdown', hideTip, true);
document.addEventListener('scroll', hideTip, true);
// What it described has moved, and it may now be on top of it.
window.addEventListener('resize', hideTip);
document.addEventListener('keydown', (event) => { if (event.key === 'Escape') hideTip(); }, true);
