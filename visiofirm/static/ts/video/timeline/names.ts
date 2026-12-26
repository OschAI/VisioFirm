/**
 * The names of the timeline's rows, left of the frames: they scroll the rows,
 * and the name of a track opens what can be done with all of it.
 */
import { h, requireId, targetOf } from '../../core/dom.js';
import { colourOf, writable } from '../state/page.js';
import { onSelection, selection } from '../state/selection.js';
import { RULER, nameOf, type ItemRow, type Layout, type TrackRow } from './layout.js';
import { scale, scrollRows } from './scale.js';
import { openTrackMenu } from './trackMenu.js';

const host = requireId('track-names');
/** As far down as the rows go, so that the last of them can be scrolled to. */
const extent = h('div', { class: 'vv-tracks__extent' });
host.append(extent);

const KINDS: Record<string, string> = { keypoints: 'skeleton', rect: 'box' };
const kindOf = (kind: string): string => KINDS[kind] ?? kind;

interface Name { element: HTMLElement; text: string }
/** The names shown, by what they are of. */
let shown = new Map<string, Name>();
/** The rows of the tracks as they are now, by the track. */
let rows = new Map<number, TrackRow>();

const buttons = (): HTMLElement[] => [...extent.querySelectorAll<HTMLElement>('button')];
const trackIn = (element: Element | null | undefined): number => Number(element?.closest<HTMLElement>('[data-track]')?.dataset.track);

function trackName(row: TrackRow): HTMLElement {
    const [name, kind] = [nameOf(row), kindOf(row.kind)];
    const dot = h('span', { class: 'vv-tracks__dot' });
    dot.style.background = colourOf(row.label, '#94a3b8');
    // Of a long name the number stays, which tells it from the others of its class.
    const text = [h('span', { class: 'vv-tracks__text' }, row.label), row.number ? h('span', {}, `#${row.number}`) : null, h('small', {}, `· ${kind}`)];
    const { trackId } = row;
    const opens = writable && trackId !== null;
    const title = opens
        ? h('button', { type: 'button', class: 'vv-tracks__name', 'aria-haspopup': 'menu', 'aria-label': `${name}, ${kind}`,
                        'data-tip': `${name} · ${kind}: split, merge or change its class`, 'data-tip-side': 'right', tabindex: '-1' }, dot, ...text)
        : h('span', { class: 'vv-tracks__name', 'data-tip': `${name} · ${kind}`, 'data-tip-side': 'right' }, dot, ...text);
    const lanes = row.lanes.map(({ key, scope }) =>
        h('span', { class: 'vv-tracks__lane', 'data-tip': `${key} · per ${scope}`, 'data-tip-side': 'right' }, `${key} · per ${scope}`));
    return h('div', { class: 'vv-tracks__row', 'data-track': trackId === null ? '' : String(trackId) }, title, ...lanes);
}

const itemName = ({ kind, name }: ItemRow): HTMLElement => h('div', { class: 'vv-tracks__row vv-tracks__row--items' },
    h('span', { class: 'vv-tracks__name', 'data-tip': `${name} · ${kind}`, 'data-tip-side': 'right' },
        `${kind === 'event' ? '◆' : '▬'} ${name}`));

/** Which one Tab comes to: the one last at, else the first. */
function keepOneInTabs(current = buttons().find(({ tabIndex }) => tabIndex === 0)): void {
    const all = buttons();
    for (const button of all) button.tabIndex = button === (current ?? all[0]) ? 0 : -1;
    // Without a button in it, it is scrolled by the keyboard itself.
    host.tabIndex = all.length ? -1 : 0;
}

/** Show the names of these rows, each beside its own; those that stay the same are left alone, with the focus. */
export function showNames(layout: Layout): void {
    const now = new Map<string, Name>();
    const put = (key: string, text: string, y: number, build: () => HTMLElement): void => {
        const old = shown.get(key);
        const name = old?.text === text ? old : { element: build(), text };
        name.element.style.top = `${y - RULER}px`;
        now.set(key, name);
        if (old === name) return;
        const hadFocus = old?.element.contains(document.activeElement);
        if (old) old.element.replaceWith(name.element);
        else extent.append(name.element);
        if (hadFocus) name.element.querySelector('button')?.focus();
    };
    rows = new Map();
    for (const row of layout.rows) {
        if (row.trackId !== null) rows.set(row.trackId, row);
        const colour = colourOf(row.label, '#94a3b8');
        put(`track ${row.trackId ?? `${row.label}:${row.kind}`}`, [nameOf(row), row.kind, colour, ...row.lanes.map(({ key, scope }) => key + scope)].join('|'),
            row.y, () => trackName(row));
    }
    for (const row of layout.itemRows) put(`task ${row.task}`, `${row.name}|${row.kind}`, row.y, () => itemName(row));
    for (const [key, { element }] of shown) if (!now.has(key)) element.remove();
    const changed = [...now].some(([key, name]) => shown.get(key) !== name) || now.size !== shown.size;
    shown = now;
    extent.style.height = `${layout.height - RULER}px`;
    if (!changed) return;
    // In the order they are seen in, which is that of the arrow keys and of a screen reader.
    extent.append(...[...now.values()].map(({ element }) => element).filter((element, at) => extent.children[at] !== element));
    keepOneInTabs();
    markSelected();
}

/** Scroll the rows; false when there are no more than are seen. */
export function scrollNames(by: number): boolean {
    if (host.scrollHeight <= host.clientHeight) return false;
    host.scrollTop += by;
    return true;
}

/** The row of the selected object stands out, and is scrolled to. */
function markSelected(): void {
    const track = selection.annotation?.track_id ?? null;
    for (const { element } of shown.values()) element.classList.toggle('is-selected', track !== null && element.dataset.track === String(track));
}

function openMenuOf(button: HTMLElement): void {
    const row = rows.get(trackIn(button));
    if (row) openTrackMenu(button, row, [...rows.values()]);
}

function moveFocus(event: KeyboardEvent): void {
    const all = buttons();
    const at = all.findIndex((button) => button === document.activeElement);
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: -1 }[event.key];
    if (at < 0 || to === undefined) return;
    event.preventDefault();
    event.stopPropagation();
    const next = all.at(to % all.length);
    keepOneInTabs(next);
    next?.focus();
}

export function initNames(): void {
    host.addEventListener('scroll', () => scrollRows(host.scrollTop));
    host.addEventListener('keydown', moveFocus);
    host.addEventListener('click', (event) => {
        const target = targetOf(event);
        const button = target instanceof Element ? target.closest<HTMLElement>('button') : null;
        if (!button) return;
        keepOneInTabs(button);
        openMenuOf(button);
    });
    onSelection((annotation) => {
        markSelected();
        const row = annotation?.track_id == null ? undefined : rows.get(annotation.track_id);
        if (!row) return;
        const [top, bottom] = [row.y - RULER, row.y - RULER + row.height];
        if (top < scale.top) host.scrollTop = top;
        else if (bottom > scale.top + host.clientHeight) host.scrollTop = bottom - host.clientHeight;
    });
}
