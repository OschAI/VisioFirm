/**
 * The objects of the image in view, listed in the side panel: each with its
 * class and colour, to pick it, lock it or hide it. Only the rows on screen
 * exist, so thousands of objects cost what a few do, and nothing is done for
 * the list while it is folded away or while an object is dragged.
 */
import { normalizeHex } from '../../core/colour.js';
import { classColour } from '../../core/annotypes/styles.js';
import { h, requireQuery } from '../../core/dom.js';
import type { Annotation } from '../../core/types.js';
import { VirtualGrid } from '../../project/browser/virtualGrid.js';
import { setHoveredAnnotation } from '../drawing.js';
import { boundsOf } from '../shared/bounds.js';
import { inView } from '../state/image.js';
import { isMarked, setMark, type Mark } from '../state/objectMarks.js';
import { shownOtherView } from '../state/otherView.js';
import { onRedraw } from '../state/redraw.js';
import { NO_POINT, onSelectionChange, select, selectPoint, selection } from '../state/selection.js';
import { ownTask } from '../state/task.js';
import { showAt, toCanvasCoords, viewport } from '../state/view.js';
import { isAnnotationListed } from '../state/visible.js';
import { followSelection } from '../taskSwitcher.js';
import { refreshBoxFilters } from '../views/viewer.js';

/** An object of the list, and its number among those of its class: a suggestion has none. */
interface Row {
    annotation: Annotation;
    number: number | null;
}

const ROW = { minWidth: 10_000, rowHeight: () => 32, gap: 0 };
const ICONS: Record<Mark, [on: string, off: string]> = { hidden: ['fa-eye-slash', 'fa-eye'], locked: ['fa-lock', 'fa-lock-open'] };
const WORDS: Record<Mark, [on: string, off: string]> = { hidden: ['Show', 'Hide'], locked: ['Unlock', 'Lock'] };

let rows: Row[] = [];
/** The row that Tab comes to; the arrow keys go on from there. */
let current = 0;

function rowsNow(): Row[] {
    const numbers = new Map<string, number>();
    const listed: Row[] = [];
    for (const annotation of inView.annotations) {
        let number: number | null = null;
        if (!annotation.isPreannotation) {
            const peers = `${ownTask(annotation)} ${annotation.label}`;
            number = (numbers.get(peers) ?? 0) + 1;
            numbers.set(peers, number);
        }
        // A class for the whole image, and what is painted, are no objects to pick.
        if (annotation.type !== 'classification' && annotation.type !== 'mask' && isAnnotationListed(annotation)) listed.push({ annotation, number });
    }
    return listed;
}

const nameOf = ({ annotation, number }: Row): string =>
    (number === null ? `${annotation.label}, suggestion` : `${annotation.label} #${number}`);

function markButton(mark: Mark): HTMLButtonElement {
    return h('button', { type: 'button', class: 'ma-row__mark', 'data-mark': mark }, h('i', { 'aria-hidden': 'true' }));
}

function createRow(): HTMLElement {
    return h('div', { class: 'ma-row' },
        h('button', { type: 'button', class: 'ma-row__name' },
            h('span', { class: 'ma-row__dot', 'aria-hidden': 'true' }), h('span', { class: 'ma-row__label' }), h('span', { class: 'ma-muted' })),
        markButton('locked'), markButton('hidden'));
}

function fillRow(element: HTMLElement, index: number): void {
    const row = rows[index];
    const { annotation, number } = row;
    const marks = { hidden: isMarked('hidden', annotation), locked: isMarked('locked', annotation) };
    element.classList.toggle('is-hidden', marks.hidden);
    element.classList.toggle('is-locked', marks.locked);
    element.classList.toggle('is-picked', annotation === selection.annotation);
    element.style.setProperty('--class-colour', normalizeHex(classColour(annotation.label)));
    const name = requireQuery('.ma-row__name', element);
    name.setAttribute('aria-pressed', String(annotation === selection.annotation));
    name.setAttribute('aria-disabled', String(marks.hidden || marks.locked));
    name.tabIndex = index === current ? 0 : -1;
    requireQuery('.ma-row__label', element).textContent = annotation.label;
    requireQuery('.ma-muted', element).textContent = number === null
        ? `Suggestion${annotation.confidence === undefined ? '' : ` ${Math.round(annotation.confidence * 100)}%`}` : `#${number}`;
    for (const mark of ['locked', 'hidden'] as const) {
        const button = requireQuery(`[data-mark="${mark}"]`, element);
        const side = marks[mark] ? 0 : 1;
        button.tabIndex = name.tabIndex;
        button.setAttribute('aria-label', `${WORDS[mark][side]} ${nameOf(row)}`);
        requireQuery('i', button).className = `fa-solid ${ICONS[mark][side]}`;
    }
}

/** Bring what is picked into view, where the picture is zoomed in on something else. */
function show(annotation: Annotation): void {
    const place = boundsOf(annotation);
    if (!place || shownOtherView()) return;
    const { zoom, width, height } = viewport;
    const { x, y } = toCanvasCoords(place.x, place.y);
    if (x < width && y < height && x + place.width * zoom > 0 && y + place.height * zoom > 0) return;
    showAt({ x: width / 2 - (place.x + place.width / 2) * zoom, y: height / 2 - (place.y + place.height / 2) * zoom, zoom });
}

function pick({ annotation }: Row): void {
    if (isMarked('hidden', annotation) || isMarked('locked', annotation)) return;
    followSelection(annotation);
    selectPoint(NO_POINT);
    select(annotation);
    show(annotation);
}

function toggle(mark: Mark, { annotation }: Row): void {
    const on = !isMarked(mark, annotation);
    setMark(mark, annotation, on);
    if (on && annotation === selection.annotation) select(null);
    refreshBoxFilters();
}

const STEPS: Record<string, (at: number) => number> = {
    ArrowDown: (at) => at + 1, ArrowUp: (at) => at - 1, Home: () => 0, End: () => rows.length - 1,
};

/** The list, with its head; what is around it is the pane's. */
export function createObjectList(): HTMLElement {
    const list = h('div', { class: 'ma-rows', role: 'group', 'aria-label': 'Objects on this image' });
    const count = h('span', { class: 'ma-muted' });
    const none = h('p', { class: 'ma-muted' }, 'No objects on this image.');
    const grid = new VirtualGrid(list, ROW, () => rows.length, createRow, fillRow);

    const refresh = (): void => {
        if (!list.clientWidth) return;
        rows = rowsNow();
        current = Math.max(0, Math.min(current, rows.length - 1));
        count.textContent = rows.length ? rows.length.toLocaleString() : '';
        none.hidden = rows.length > 0;
        grid.refresh();
    };
    // An object that is dragged stays the same row.
    onRedraw((holds) => { if (!holds) refresh(); });
    // What is picked stays in view when its form takes a part of the panel.
    new ResizeObserver(() => {
        refresh();
        if (selection.annotation) grid.scrollToIndex(current);
    }).observe(list);
    onSelectionChange((chosen) => {
        if (!chosen || !list.clientWidth) return;
        rows = rowsNow();
        const at = rows.findIndex(({ annotation }) => annotation === chosen);
        if (at < 0) return;
        current = at;
        grid.refresh();
        grid.scrollToIndex(at);
    });
    list.addEventListener('click', ({ target }) => {
        const row = rows[grid.indexOf(target)];
        const button = target instanceof Element ? target.closest<HTMLElement>('button') : null;
        if (!row || !button) return;
        current = grid.indexOf(button);
        const { mark } = button.dataset;
        if (mark === 'hidden' || mark === 'locked') toggle(mark, row);
        else pick(row);
    });
    list.addEventListener('keydown', (event) => {
        const step = STEPS[event.key];
        if (!step || !(event.target instanceof HTMLButtonElement) || event.ctrlKey || event.metaKey || event.altKey) return;
        event.preventDefault();
        const { mark } = event.target.dataset;
        current = Math.max(0, Math.min(step(grid.indexOf(event.target)), rows.length - 1));
        grid.scrollToIndex(current);
        grid.refresh();
        grid.cellOf(current)?.querySelector<HTMLElement>(mark ? `[data-mark="${mark}"]` : '.ma-row__name')?.focus();
    });
    list.addEventListener('pointerover', ({ target }) => setHoveredAnnotation(rows[grid.indexOf(target)]?.annotation ?? null));
    list.addEventListener('pointerleave', () => setHoveredAnnotation(null));
    return h('div', { class: 'ma-objects' }, h('h2', { class: 'ma-section-title' }, 'Objects ', count), none, list);
}
