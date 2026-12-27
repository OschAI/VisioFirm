/**
 * What the images loaded so far need: how many lines of fields a card has, and
 * the columns of the list that say something. It only grows, as pages come, so
 * that nothing the person looks at gets smaller.
 */
import type { ImageSummary } from '../../core/types.js';
import { filters, sortedColumn } from './filters.js';
import type { GridColumn } from './columns.js';
import { view } from './view.js';

/** Fields that lie on the thumbnail of a card. */
const ON_THUMBNAIL: ReadonlySet<string> = new Set(['thumbnail', 'status', 'index']);
/** The width a short field takes on a card, about; as many as fit share a line. */
const SHORT_FIELD = 75;

/** The view's columns that were measured. */
let columns: GridColumn[] = [];
let measured = new WeakSet<ImageSummary>();
/** The columns some image has a value for. */
let filled = new Set<string>();
/** The fields that cards have, each once: "wss" for a wide one and two short ones. */
let shapes = new Set<string>();
/** Other images are to come: what these needed is forgotten with the first of them. */
let stale = false;

/** The columns laid out now, and what that layout was made of. */
let laidOut: GridColumn[] = view.columns;
let made = '';
export const columnsNow = (): GridColumn[] => laidOut;

/** Start anew with the next images, which others than these will be. */
export function forgetFit(): void {
    stale = true;
}

function measure(image: ImageSummary): void {
    const probe = document.createElement('span');
    const has = columns.filter((column) => column.fill(probe, image, 0));
    for (const { key } of has) filled.add(key);
    shapes.add(has.filter(({ key }) => !ON_THUMBNAIL.has(key)).map(({ wide }) => (wide ? 'w' : 's')).join(''));
}

/**
 * The list's columns. Of the default ones, a built-in column nothing is in is
 * left out; one a person chose, sorts or filters by always stands there.
 */
function listColumns(): GridColumn[] {
    if (view.chosen.length || !filled.size) return view.columns;
    const sorted = sortedColumn()?.key;
    return view.columns.filter(({ key, locked, custom }) =>
        locked || custom || filled.has(key) || key === sorted || filters.columns.has(key));
}

/** Take the images in hand into account; true when the cells must be laid out anew. */
export function fitTo(images: readonly ImageSummary[]): boolean {
    if (columns !== view.columns || (stale && images.length)) {
        measured = new WeakSet();
        filled = new Set();
        shapes = new Set();
        stale = false;
        columns = view.columns;
    }
    for (const image of images) {
        if (measured.has(image)) continue;
        measured.add(image);
        measure(image);
    }
    laidOut = view.list ? listColumns() : view.columns;
    const before = made;
    made = [...laidOut.map(({ key }) => key), ...shapes].join();
    return made !== before;
}

/** The lines of fields under the thumbnail of the fullest card, of this width. */
export function cardLines(width: number): number {
    const perLine = Math.max(1, Math.floor(width / SHORT_FIELD));
    const lines = [...shapes].map((shape) => (shape.match(new RegExp(`w|s{1,${perLine}}`, 'g')) ?? []).length);
    return Math.max(1, ...lines);
}
