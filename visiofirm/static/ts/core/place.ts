/**
 * Where a floating part goes: beside its anchor on the side asked for, on the
 * opposite side when that one has no room, and slid along so it stays on
 * screen. The tooltip, the select's list, the date panel and the save log
 * all float in the top layer (the popover API), so no dialog or scrolling
 * panel clips them, and this is the one place that positions them.
 */

const SIDES = ['top', 'bottom', 'left', 'right'] as const;
export type Side = typeof SIDES[number];

/** The side a `data-tip-side` names; above when it names none. */
export const sideOf = (name: string | undefined): Side => SIDES.find((side) => side === name) ?? 'top';

const OPPOSITE: Record<Side, Side> = { top: 'bottom', bottom: 'top', left: 'right', right: 'left' };
const MARGIN = 8;

/** Position `floating` (position: fixed) next to `anchor`; returns the side used. */
export function placeNear(floating: HTMLElement, anchor: Element, side: Side = 'bottom', gap = 6,
                          align: 'center' | 'start' = 'center'): Side {
    const a = anchor.getBoundingClientRect();
    const f = floating.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const room: Record<Side, number> = { top: a.top, bottom: vh - a.bottom, left: a.left, right: vw - a.right };
    const needed = side === 'top' || side === 'bottom' ? f.height : f.width;
    const used = room[side] >= needed + gap + MARGIN || room[side] >= room[OPPOSITE[side]] ? side : OPPOSITE[side];

    let left: number;
    let top: number;
    if (used === 'top' || used === 'bottom') {
        top = used === 'top' ? a.top - gap - f.height : a.bottom + gap;
        left = align === 'start' ? a.left : a.left + a.width / 2 - f.width / 2;
    } else {
        left = used === 'left' ? a.left - gap - f.width : a.right + gap;
        top = a.top + a.height / 2 - f.height / 2;
    }
    const clampedLeft = Math.max(MARGIN, Math.min(left, vw - f.width - MARGIN));
    const clampedTop = Math.max(MARGIN, Math.min(top, vh - f.height - MARGIN));
    floating.style.left = `${clampedLeft}px`;
    floating.style.top = `${clampedTop}px`;
    // The arrow keeps pointing at the anchor after the slide.
    const arrow = used === 'top' || used === 'bottom'
        ? a.left + a.width / 2 - clampedLeft
        : a.top + a.height / 2 - clampedTop;
    floating.style.setProperty('--vf-tip-arrow', `${Math.round(arrow)}px`);
    floating.dataset.side = used;
    return used;
}

/**
 * Slide a panel its stylesheet placed back into what shows it: the window, and
 * the boxes around it that cut what leaves them.
 */
export function keepInside(panel: HTMLElement): void {
    panel.style.translate = '';
    let left = 0;
    let right = window.innerWidth;
    for (let up = panel.parentElement; up; up = up.parentElement) {
        if (getComputedStyle(up).overflowX === 'visible') continue;
        const frame = up.getBoundingClientRect();
        left = Math.max(left, frame.left);
        right = Math.min(right, frame.right);
    }
    const box = panel.getBoundingClientRect();
    const slide = Math.max(left + MARGIN - box.left, 0) || Math.min(right - MARGIN - box.right, 0);
    if (slide) panel.style.translate = `${slide}px`;
}

let ids = 0;
/** A unique id for ARIA references between the parts of a component. */
export function uid(prefix: string): string {
    ids += 1;
    return `${prefix}-${ids}`;
}
