/** The cells of the grid, the list and the strip beside the editor. */
import { h, queryAll, requireQuery } from '../../core/dom.js';
import { preferences, type Preferences } from '../../core/preferences.js';
import { cameBack } from '../../core/session.js';
import { setTip } from '../../ui/tooltip.js';
import { statusOf, type GridColumn } from './columns.js';
import { lastOpen } from './opening.js';
import { isSelected } from './selection.js';
import { imageAt } from './source.js';
import { view } from './view.js';
import type { GridLayout } from './virtualGrid.js';

/** Cards at each thumbnail size a person can pick in their preferences, unless the project's view fixes a count per row. */
const CARD_SIZE: Record<Preferences['thumbnail_size'], { minWidth: number; gap: number }> = {
    small: { minWidth: 130, gap: 10 },
    medium: { minWidth: 180, gap: 14 },
    large: { minWidth: 260, gap: 16 },
};
const CARD_PADDING = 16;
const FIELD_LINE = 20;
/** Short fields share a line on a card, this many to a line. */
const FIELDS_PER_LINE = 3;
const LIST: GridLayout = { minWidth: 10_000, rowHeight: () => 56, gap: 0 };
export const STRIP: GridLayout = { minWidth: 10_000, rowHeight: () => 76, gap: 6 };
/** About two minutes in all, each wait twice the last. */
const THUMBNAIL_TRIES = 8;

/** The fields after the thumbnail, in the order a card or a row shows them. */
const fields = (): GridColumn[] => view.columns.filter((column) => column.key !== 'thumbnail');

export function gridLayout(): GridLayout {
    if (view.list) return LIST;
    const size = CARD_SIZE[preferences.thumbnail_size];
    // Lines as the fields flow: a wide one takes a line, short ones share one.
    let lines = 0;
    let onLine = 0;
    for (const column of fields()) {
        if (column.key === 'status') continue;
        if (column.wide || onLine === FIELDS_PER_LINE) onLine = 0;
        if (onLine === 0) lines += 1;
        onLine = column.wide ? 0 : onLine + 1;
    }
    return {
        ...size,
        columns: view.perRow ?? undefined,
        // A 4:3 thumbnail across the card, then one line per row of fields.
        rowHeight: (width) => Math.round((width - CARD_PADDING) * 0.75) + CARD_PADDING + lines * FIELD_LINE,
    };
}

export function gridCell(): HTMLElement {
    // The whole card opens the image on a click; from the keyboard its Open button, shown when focused, does.
    const element = h('div', { class: 'vb-cell', 'data-tour': 'picture' },
        h('input', { type: 'checkbox', class: 'vf-check vb-check' }),
        h('button', { type: 'button', class: 'vf-btn vf-btn--sm vb-open' }, 'Open'));
    const thumb = thumbnailImage();
    if (!view.list) element.append(thumb);
    for (const column of view.columns) {
        if (column.key === 'thumbnail') {
            if (view.list) element.append(thumb);
            continue;
        }
        element.append(h('span', {
            class: `vb-f${column.wide ? ' vb-f--wide' : ''}`, 'data-col': column.key, 'data-unit': column.unit ?? false,
        }));
    }
    return element;
}

/** A thumbnail. A 3D scene has none until it is converted: the server sends one empty pixel, and it is asked again. */
function thumbnailImage(): HTMLImageElement {
    const img = h('img', { class: 'vb-thumb', alt: '', decoding: 'async' });
    let tries = 0;
    img.addEventListener('load', () => {
        const url = img.dataset.url;
        const waiting = img.naturalWidth === 1;
        img.parentElement?.classList.toggle('is-converting', waiting);
        if (!url || !waiting) return;
        if (img.getAttribute('src') === url) tries = 0;
        if (tries >= THUMBNAIL_TRIES) return;
        window.setTimeout(() => {
            if (img.dataset.url !== url || !img.isConnected) return;
            tries += 1;
            img.src = `${url}&again=${tries}`;
        }, 1000 * 2 ** Math.min(tries, 5));
    });
    img.addEventListener('error', () => {
        const { url } = img.dataset;
        if (url) void cameBack().then((back) => { if (back && img.dataset.url === url) img.src = url; });
    });
    return img;
}

function showThumbnail(element: HTMLElement, url: string | null): void {
    const img = requireQuery<HTMLImageElement>('.vb-thumb', element);
    if (img.dataset.url === (url ?? undefined)) return;
    img.parentElement?.classList.remove('is-converting');
    if (url) {
        img.dataset.url = url;
        img.src = url;
    } else {
        delete img.dataset.url;
        img.removeAttribute('src');
    }
}

export function fillGrid(element: HTMLElement, index: number): void {
    const image = imageAt(index);
    const cells = queryAll('.vb-f', element);
    element.classList.toggle('is-loading', !image);
    showThumbnail(element, image?.thumbnail ?? null);
    if (!image) {
        for (const cell of cells) cell.replaceChildren();
        return;
    }
    setTip(element, image.filename);
    element.dataset.status = statusOf(image);
    element.classList.toggle('is-selected', isSelected(image.filename));
    fields().forEach((column, slot) => {
        // A card has no header to say a column is empty, so an empty field takes no room.
        cells[slot].hidden = !column.fill(cells[slot], image, index) && !view.list;
    });
    const check = requireQuery<HTMLInputElement>('.vb-check', element);
    check.checked = isSelected(image.filename);
    check.setAttribute('aria-label', `Select ${image.filename}`);
    requireQuery('.vb-open', element).setAttribute('aria-label', `Open ${image.filename}`);
}

export function stripCell(): HTMLElement {
    return h('div', { class: 'vb-cell' }, h('span', { class: 'vb-index' }), thumbnailImage());
}

/** The images with work that is not saved. */
let unsaved: ReadonlySet<string> = new Set();

/** Mark these in the strip as not saved; false when they are marked already. */
export function markUnsaved(filenames: ReadonlySet<string>): boolean {
    if (filenames.size === unsaved.size && [...filenames].every((filename) => unsaved.has(filename))) return false;
    unsaved = filenames;
    return true;
}

export function fillStrip(element: HTMLElement, index: number): void {
    const image = imageAt(index);
    element.classList.toggle('is-loading', !image);
    element.classList.toggle('is-current', index === lastOpen());
    requireQuery('.vb-index', element).textContent = String(index + 1);
    showThumbnail(element, image?.thumbnail ?? null);
    const isUnsaved = image !== undefined && unsaved.has(image.filename);
    element.classList.toggle('is-unsaved', isUnsaved);
    if (!image) return;
    setTip(element, isUnsaved ? `${image.filename}: not saved yet` : image.filename);
    element.dataset.status = statusOf(image);
}
