import { api } from './api.js';
import { dayIso, parseDay } from './days.js';
import { h, initPopover, query, queryAll, requireId, setPicked } from './dom.js';
import { currentImageIndex, media, setCurrentImageIndex } from './globals.js';
import { selectImage } from './imageHandling.js';
import {
    allColumns, customColumns, menuOrder, setCustomColumns, shownColumns, statusOf, type GridColumn,
} from './gridColumns.js';
import { isNumericFormat, resolveFormat } from './schemaData.js';
import { onPreferencesChange, preferences, type Preferences } from './preferences.js';
import type {
    AttributeDef, ColumnFormat, FilterGroup, FilterOp, FilterRule, GridView, ImageCounts, ImageOrder, ImageQuery,
    ImageStatus, ImageSummary, QueueKind, ProjectSchemaDocument,
} from './types.js';
import { createFilterBuilder, type FilterBuilder } from './filterBuilder.js';
import { VirtualGrid, type GridLayout } from './virtualGrid.js';
import { dateRange, type DateSpan } from './ui/daterange.js';
import { placeNear } from './ui/place.js';
import { enhanceSelect, refreshSelect } from './ui/select.js';
import { enhanceStepper } from './ui/stepper.js';
import { setTip } from './ui/tooltip.js';
import { notifyError, type Note } from './ui/tray.js';
import { prefetchScene } from './viewModes.js';
import { startVisit } from './timeTracking.js';

/**
 * The image browser: the grid and list of the grid view, and the strip beside
 * the editor.
 *
 * Nothing holds the whole project. Images arrive a page at a time, as the
 * views scroll to them, into a bounded cache; filtering, sorting and search
 * happen on the server. The views are virtualised, so the DOM holds only the
 * cells on screen however many images there are.
 */

const PAGE_SIZE = 200;
/** Pages kept in memory: 40 x 200 = 8,000 images, the rest are dropped and re-fetched. */
const CACHED_PAGES = 40;
/** "Select all" stops here: bulk actions on more go through filters, not a checkbox. */
const SELECT_ALL_LIMIT = 10_000;
const SEARCH_DELAY_MS = 250;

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
const STRIP: GridLayout = { minWidth: 10_000, rowHeight: () => 76, gap: 6 };
const SAVE_VIEW_DELAY_MS = 400;
/** About two minutes in all, each wait twice the last. */
const THUMBNAIL_TRIES = 8;

/** The images matching the current filter, fetched by page on demand. */
class ImageSource {
    filter: ImageQuery = { order: 'id' };
    counts: ImageCounts | null = null;
    private pages = new Map<number, ImageSummary[]>();
    /** The cursor that starts page n, learned from page n - 1. */
    private cursors = new Map<number, string>();
    private loading = new Map<number, Promise<void>>();
    private generation = 0;
    private failure: Note | null = null;

    constructor(private readonly project: string, private readonly changed: () => void) {}

    get length(): number {
        return this.counts?.matching ?? 0;
    }

    /** Push the active custom-column filters, structured rules and sort into the query. */
    syncFilters(): void {
        const filters: string[] = [];
        for (const [key, entries] of columnFilters) {
            for (const entry of entries) {
                if (entry.value !== '') filters.push(`col.${key}__${entry.op}=${entry.value}`);
            }
        }
        const token = currentSortToken();
        const sort = token ?? undefined;
        const order = this.filter.order ?? 'id';
        this.filter = {
            ...this.filter,
            order,
            filters: filters.length ? filters : undefined,
            filter: ruleFilter ?? undefined,
            sort,
        };
    }

    async reload(): Promise<void> {
        this.syncFilters();
        const generation = ++this.generation;
        let counts: ImageCounts;
        try {
            counts = await api.images.counts(this.project, this.filter);
        } catch (error) {
            if (generation === this.generation) this.failed(error, () => void this.reload());
            return;
        }
        if (generation !== this.generation) return;
        this.counts = counts;
        this.pages.clear();
        this.cursors.clear();
        this.loading.clear();
        this.changed();
    }

    /** One notice for images that did not load, whatever asked for them. */
    private failed(error: unknown, retry: () => void): void {
        this.failure?.close();
        this.failure = notifyError('Could not load the images', error, { retry });
        if (!this.counts) requireId('image-grid-empty').textContent = 'The images could not be loaded.';
    }

    get(index: number): ImageSummary | undefined {
        return this.pages.get(Math.floor(index / PAGE_SIZE))?.[index % PAGE_SIZE];
    }

    /** The image at an index, fetching its page if need be. */
    async at(index: number): Promise<ImageSummary | undefined> {
        await this.load(Math.floor(index / PAGE_SIZE));
        return this.get(index);
    }

    /** Fetch the pages covering indices `from`..`to`, if they are not in hand. */
    ensure(from: number, to: number): void {
        for (let page = Math.floor(from / PAGE_SIZE); page <= Math.floor(to / PAGE_SIZE); page++) {
            void this.load(page);
        }
    }

    private load(page: number): Promise<void> {
        if (page < 0 || page * PAGE_SIZE >= this.length || this.pages.has(page)) return Promise.resolve();
        const pending = this.loading.get(page);
        if (pending) return pending;
        const generation = this.generation;
        const after = this.cursors.get(page);
        const request = api.images.page(this.project, {
            ...this.filter,
            limit: PAGE_SIZE,
            // Walking on from the previous page is an index seek; a jump
            // without its cursor falls back to an offset.
            ...(after ? { after } : { offset: page * PAGE_SIZE }),
        }).then((result) => {
            if (generation !== this.generation) return;
            this.pages.set(page, result.items);
            if (result.next_cursor) this.cursors.set(page + 1, result.next_cursor);
            this.evict(page);
            this.changed();
        }).catch((error: unknown) => {
            if (generation === this.generation) this.failed(error, () => void this.load(page));
        }).finally(() => {
            if (generation === this.generation) this.loading.delete(page);
        });
        this.loading.set(page, request);
        return request;
    }

    /** Keep the cache bounded: drop the pages furthest from the one just loaded. */
    private evict(around: number): void {
        if (this.pages.size <= CACHED_PAGES) return;
        const far = [...this.pages.keys()].sort((a, b) => Math.abs(b - around) - Math.abs(a - around));
        for (const page of far.slice(0, this.pages.size - CACHED_PAGES)) this.pages.delete(page);
    }

    update(filename: string, change: Partial<ImageSummary>): void {
        for (const items of this.pages.values()) {
            const item = items.find((image) => image.filename === filename);
            if (item) Object.assign(item, change);
        }
    }

    async indexOf(filename: string): Promise<number | null> {
        return (await api.images.position(this.project, filename, this.filter)).index;
    }

    /** Up to `limit` matching images, page by page. */
    async collect(limit: number): Promise<ImageSummary[]> {
        const out: ImageSummary[] = [];
        let after: string | undefined;
        while (out.length < Math.min(limit, this.length)) {
            const page = await api.images.page(this.project, {
                ...this.filter, limit: Math.min(500, limit - out.length), after,
            });
            out.push(...page.items);
            if (!page.next_cursor) break;
            after = page.next_cursor;
        }
        return out;
    }
}

let source: ImageSource;
let grid: VirtualGrid;
let strip: VirtualGrid;
/** Selected images, filename to URL. */
const selection = new Map<string, string>();
let onSelectionChange: () => void = () => {};
let view: GridView = { columns: [], per_row: null };
let shown: GridColumn[] = shownColumns([]);
let asList = false;
/** The project's schema fields, for deriving custom column formats and choice filters. */
let schemaFields: AttributeDef[] = [];
/** Custom column sort and filters, kept in the browser for this visit. */
let columnSort: { key: string; dir: 'asc' | 'desc' } | null = null;
type FilterEntry = { op: string; value: string };
const columnFilters = new Map<string, FilterEntry[]>();
let closeFilterMenu: (() => void) | null = null;
/** Structured filter tree (filter= JSON) and new sort token, kept in the browser for this visit. */
let ruleFilter: FilterGroup | null = null;
let sortOrder: string | null = null;
/** Save the view (columns, layout, filter, sort) for this person; set in initImageBrowser. */
let persistView: () => void = () => {};
let writeUrl: () => void = () => {};

/** The fields after the thumbnail, in the order a card or a row shows them. */
const fields = (): GridColumn[] => shown.filter((column) => column.key !== 'thumbnail');

function cardLayout(): GridLayout {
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
        columns: view.per_row ?? undefined,
        // A 4:3 thumbnail across the card, then one line per row of fields.
        rowHeight: (width) => Math.round((width - CARD_PADDING) * 0.75) + CARD_PADDING + lines * FIELD_LINE,
    };
}

function gridCell(): HTMLElement {
    // The whole card opens the image on a click; from the keyboard its Open button, shown when focused, does.
    const element = h('div', { class: 'vb-cell' },
        h('input', { type: 'checkbox', class: 'vf-check vb-check' }),
        h('button', { type: 'button', class: 'vf-btn vf-btn--sm vb-open' }, 'Open'));
    const thumb = thumbnailImage();
    if (!asList) element.append(thumb);
    for (const column of shown) {
        if (column.key === 'thumbnail') {
            if (asList) element.append(thumb);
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
    return img;
}

function showThumbnail(img: HTMLImageElement, url: string | null): void {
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

function fillGrid(element: HTMLElement, index: number): void {
    const image = source.get(index);
    const img = query<HTMLImageElement>('.vb-thumb', element);
    const cells = queryAll('.vb-f', element);
    element.classList.toggle('is-loading', !image);
    if (!image) {
        showThumbnail(img, null);
        for (const cell of cells) cell.replaceChildren();
        source.ensure(index, index);
        return;
    }
    showThumbnail(img, image.thumbnail);
    setTip(element, image.filename);
    element.dataset.status = statusOf(image);
    element.classList.toggle('is-selected', selection.has(image.filename));
    fields().forEach((column, slot) => {
        // A card has no header to say a column is empty, so an empty field takes no room.
        cells[slot].hidden = !column.fill(cells[slot], image, index) && !asList;
    });
    const check = query<HTMLInputElement>('.vb-check', element);
    check.checked = selection.has(image.filename);
    check.setAttribute('aria-label', `Select ${image.filename}`);
    query('.vb-open', element).setAttribute('aria-label', `Open ${image.filename}`);
}

function stripCell(): HTMLElement {
    return h('div', { class: 'vb-cell' },
             h('span', { class: 'vb-index' }), thumbnailImage());
}

function fillStrip(element: HTMLElement, index: number): void {
    const image = source.get(index);
    const img = query<HTMLImageElement>('.vb-thumb', element);
    element.classList.toggle('is-loading', !image);
    element.classList.toggle('is-current', index === currentImageIndex);
    query('.vb-index', element).textContent = String(index + 1);
    if (!image) {
        showThumbnail(img, null);
        source.ensure(index, index);
        return;
    }
    showThumbnail(img, image.thumbnail);
    setTip(element, image.filename);
    element.dataset.status = statusOf(image);
}

let columnQueryChanged: () => void = () => {};

function describeFilter(column: GridColumn | undefined, entry: FilterEntry): string {
    const fmt = column?.format ?? 'text';
    if (entry.op === 'gte') return `${fmt === 'date' || fmt === 'datetime' ? 'from' : '≥'} ${entry.value}`;
    if (entry.op === 'lte') return `${fmt === 'date' || fmt === 'datetime' ? 'to' : '≤'} ${entry.value}`;
    if (entry.op === 'gt') return `> ${entry.value}`;
    if (entry.op === 'lt') return `< ${entry.value}`;
    if (entry.op === 'contains') return `contains “${entry.value}”`;
    if (entry.op === 'has') return `has “${entry.value}”`;
    if (entry.op === 'in') return `: ${entry.value.split(',').join(', ')}`;
    if (entry.op === 'ne') return `≠ ${entry.value}`;
    if (entry.op === 'exists') return entry.value === '0' ? 'empty' : 'set';
    return `: ${entry.value}`;
}

function renderFilterChips(): void {
    const host = document.getElementById('column-filters');
    if (!host) return;
    const chips: HTMLElement[] = [];
    for (const [key, entries] of columnFilters) {
        const column = allColumns().find((candidate) => candidate.key === key);
        const label = column?.label ?? key;
        const description = entries.map((entry) => describeFilter(column, entry)).join(' · ');
        chips.push(h('span', { class: 'vb-filter-chip', 'data-col': key }, h('span', {}, `${label} ${description}`),
            h('button', {
                type: 'button', 'aria-label': `Remove ${label} filter`,
                onclick: () => {
                    columnFilters.delete(key);
                    columnQueryChanged();
                    renderFilterChips();
                    renderHeader(requireId('image-grid'));
                },
            }, '×')));
    }
    host.replaceChildren(...chips);
    host.hidden = chips.length === 0;
}

function cycleSort(key: string): void {
    if (!columnSort || columnSort.key !== key) columnSort = { key, dir: 'asc' };
    else if (columnSort.dir === 'asc') columnSort = { key, dir: 'desc' };
    else columnSort = null;
    sortOrder = null;
    const select = document.getElementById('image-order') as HTMLSelectElement | null;
    if (select) {
        select.value = 'id';
        refreshSelect(select);
    }
    if (source) {
        source.filter = { ...source.filter, order: 'id', sort: currentSortToken() ?? undefined };
    }
    persistView();
    writeUrl();
    columnQueryChanged();
    renderHeader(requireId('image-grid'));
}

function closeFilterPopover(): void {
    closeFilterMenu?.();
}

function openFilterMenu(column: GridColumn, anchor: HTMLElement): void {
    closeFilterPopover();
    const defn = column.defn;
    if (!defn) return;
    const fmt = (defn.format ?? column.format ?? resolveFormat(defn, schemaFields)) as ColumnFormat;
    const fieldDef = defn.source.type === 'field' ? schemaFields.find((defn2) => defn2.key === (defn.source as { field: string }).field) : undefined;
    const existing = columnFilters.get(defn.key) ?? [];
    const body = h('div', { class: 'vb-filter__body' });
    let readEntries: () => FilterEntry[] = () => [];

    const isChoice = fmt === 'choice' || fmt === 'boolean'
        || (fieldDef && ['choice', 'select', 'multi', 'bool', 'boolean'].includes(fieldDef.type));
    if (fmt === 'date' || fmt === 'datetime') {
        const fromEntry = existing.find((entry) => entry.op === 'gte');
        const toEntry = existing.find((entry) => entry.op === 'lte');
        const from = parseDay(fromEntry?.value);
        const to = parseDay(toEntry?.value);
        const today = new Date();
        today.setHours(0, 0, 0, 0);
        const weekAgo = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 6);
        // Matches the picker's own default (Last 7 days) when no filter exists yet.
        let span: DateSpan = from && to ? { from, to } : { from: weekAgo, to: today };
        body.append(h('p', { class: 'vf-hint' }, 'Pick the first and last day to keep.'),
            dateRange({
                label: column.label,
                value: span,
                latest: new Date(2200, 0, 1),
                onChange: (next) => { span = next; },
            }));
        readEntries = () => [
            { op: 'gte', value: fmt === 'datetime' ? `${dayIso(span.from)}T00:00:00` : dayIso(span.from) },
            { op: 'lte', value: fmt === 'datetime' ? `${dayIso(span.to)}T23:59:59.999999` : dayIso(span.to) },
        ];
    } else if (isChoice) {
        const boolField = fmt === 'boolean' || fieldDef?.type === 'bool' || fieldDef?.type === 'boolean';
        const options = boolField ? ['true', 'false'] : (fieldDef?.options ?? []);
        const multi = fieldDef?.type === 'multi';
        const selected = new Set<string>();
        for (const entry of existing) {
            if (entry.op === 'contains') selected.add(entry.value);
            else if (entry.op === 'in' || entry.op === 'eq') entry.value.split(',').forEach((part) => selected.add(part.trim()));
            else if (entry.op === 'has') selected.add(entry.value);
        }
        if (!options.length) {
            const input = h('input', { type: 'text', class: 'vf-input', placeholder: 'Choose…', 'aria-label': `${column.label} value` });
            input.value = existing[0]?.value ?? '';
            body.append(h('label', { class: 'vb-filter__label' }, 'Value', input));
            readEntries = () => (input.value.trim() ? [{ op: 'in', value: input.value.trim() }] : []);
        } else {
            const chips = options.map((option) => {
                const label = boolField ? (option === 'true' ? 'true' : 'false') : option;
                const button = h('button', {
                    type: 'button', class: 'vf-chip vb-filter__chip', 'data-value': option,
                }, label);
                setPicked(button, selected.has(option));
                button.addEventListener('click', () => {
                    if (selected.has(option)) selected.delete(option);
                    else selected.add(option);
                    setPicked(button, selected.has(option));
                });
                return button;
            });
            body.append(h('div', { class: 'vb-filter__chips', role: 'group', 'aria-label': `${column.label} values` }, ...chips));
            readEntries = () => {
                if (!selected.size) return [];
                const values = [...selected].map((option) => (boolField ? (option === 'true' ? '1' : '0') : option));
                if (multi) return values.map((value) => ({ op: 'has', value }));
                return [{ op: 'in', value: values.join(',') }];
            };
        }
    } else if (isNumericFormat(fmt)) {
        const minInput = h('input', {
            type: 'text', class: 'vf-input', 'data-stepper': 'sm', inputmode: 'decimal',
            'aria-label': `${column.label} minimum`, placeholder: 'Any',
        });
        const maxInput = h('input', {
            type: 'text', class: 'vf-input', 'data-stepper': 'sm', inputmode: 'decimal',
            'aria-label': `${column.label} maximum`, placeholder: 'Any',
        });
        const low = existing.find((entry) => entry.op === 'gte');
        const high = existing.find((entry) => entry.op === 'lte');
        if (low) minInput.value = low.value;
        if (high) maxInput.value = high.value;
        body.append(h('p', { class: 'vf-hint' }, 'A range of values.'),
            h('div', { class: 'vb-filter__range' },
                h('label', { class: 'vb-filter__label' }, 'Min', minInput),
                h('label', { class: 'vb-filter__label' }, 'Max', maxInput)));
        enhanceStepper(minInput);
        enhanceStepper(maxInput);
        readEntries = () => {
            const entries: FilterEntry[] = [];
            const minText = minInput.value.trim();
            const maxText = maxInput.value.trim();
            if (minText !== '' && Number.isFinite(Number(minText))) entries.push({ op: 'gte', value: String(Number(minText)) });
            if (maxText !== '' && Number.isFinite(Number(maxText))) entries.push({ op: 'lte', value: String(Number(maxText)) });
            return entries;
        };
    } else {
        const input = h('input', { type: 'text', class: 'vf-input', 'aria-label': `${column.label} contains`, placeholder: 'Contains…' });
        input.value = existing[0]?.value ?? '';
        const opSelect = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': 'Filter type' },
            h('option', { value: 'contains' }, 'Contains'),
            h('option', { value: 'eq' }, 'Equals'),
            h('option', { value: 'ne' }, 'Is not'));
        opSelect.value = existing[0]?.op ?? 'contains';
        body.append(h('label', { class: 'vb-filter__label' }, 'Filter', opSelect),
            h('label', { class: 'vb-filter__label' }, 'Value', input));
        enhanceSelect(opSelect);
        readEntries = () => (input.value.trim() ? [{ op: opSelect.value, value: input.value.trim() }] : []);
    }

    const apply = (): void => {
        const entries = readEntries();
        if (entries.length) columnFilters.set(defn.key, entries);
        else columnFilters.delete(defn.key);
        closeFilterPopover();
        columnQueryChanged();
        renderFilterChips();
        renderHeader(requireId('image-grid'));
    };
    const clear = (): void => {
        columnFilters.delete(defn.key);
        closeFilterPopover();
        columnQueryChanged();
        renderFilterChips();
        renderHeader(requireId('image-grid'));
    };
    const pop = h('div', {
        class: 'vf-float vb-filter-pop', role: 'dialog', 'aria-label': `Filter ${column.label}`,
    }, h('h2', { class: 'vb-filter__title' }, column.label),
        body,
        h('div', { class: 'vb-filter__actions' },
            h('button', { type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', onclick: clear }, 'Clear'),
            h('button', { type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', onclick: () => closeFilterPopover() }, 'Cancel'),
            h('button', { type: 'button', class: 'vf-btn vf-btn--sm vf-btn--primary', onclick: apply }, 'Apply')));
    pop.popover = 'manual';
    document.body.append(pop);
    pop.showPopover();
    placeNear(pop, anchor, 'bottom', 6, 'start');
    anchor.setAttribute('aria-expanded', 'true');
    const outside = (event: PointerEvent): void => {
        if (!pop.contains(event.target as Node) && !anchor.contains(event.target as Node)) closeFilterPopover();
    };
    const escape = (event: KeyboardEvent): void => {
        if (event.key === 'Escape') closeFilterPopover();
    };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', escape);
    closeFilterMenu = () => {
        document.removeEventListener('pointerdown', outside);
        document.removeEventListener('keydown', escape);
        anchor.setAttribute('aria-expanded', 'false');
        if (pop.matches(':popover-open')) pop.hidePopover();
        pop.remove();
        closeFilterMenu = null;
    };
}

/** The list's header row, sticky inside the scroller, and the tracks its rows share. */
function renderHeader(gridElement: HTMLElement): void {
    const head = requireId('image-grid-head');
    head.replaceChildren(...shown.map((column) => {
        if (!column.custom || !column.defn) return h('span', { 'data-col': column.key }, column.label);
        const sorted = columnSort?.key === column.key ? (columnSort.dir === 'asc' ? ' ↑' : ' ↓') : '';
        const sortable = column.defn.sortable !== false;
        const filterable = column.defn.filterable !== false;
        const title = sortable
            ? h('button', {
                type: 'button', class: 'vb-head__sort', 'data-sort': column.key,
                'aria-label': `Sort by ${column.label}${columnSort?.key === column.key ? ` (${columnSort.dir === 'asc' ? 'ascending' : 'descending'})` : ''}`,
                onclick: (event: Event) => { event.stopPropagation(); cycleSort(column.key); },
            }, `${column.label}${sorted}`)
            : h('span', {}, column.label);
        const filter = filterable
            ? h('button', {
                type: 'button', class: 'vb-head__filter', 'data-filter-col': column.key,
                'aria-label': `Filter ${column.label}`, 'aria-haspopup': 'dialog', 'aria-expanded': 'false',
                onclick: (event: Event) => { event.stopPropagation(); openFilterMenu(column, event.currentTarget as HTMLElement); },
            }, h('i', { class: `fas fa-filter${columnFilters.has(column.key) ? ' is-on' : ''}`, 'aria-hidden': 'true' }))
            : null;
        return h('span', { 'data-col': column.key, class: 'vb-head__custom' }, title, filter);
    }));
    head.hidden = !asList;
    gridElement.style.setProperty('--vb-columns', shown.map((column) => column.width).join(' '));
    // Every track at its narrowest (a column's first length), and the row's own padding and borders.
    const narrowest = shown.reduce((sum, column) => sum + Number(/\d+/.exec(column.width)?.[0] ?? 0), 54);
    gridElement.style.setProperty('--vb-width', `${narrowest}px`);
}

function showCounts(): void {
    const counts = source.counts;
    queryAll('[data-count]').forEach((badge) => {
        const value = counts?.[badge.dataset.count as keyof ImageCounts];
        badge.textContent = value === undefined ? '' : value.toLocaleString();
    });
    const matchBadge = document.getElementById('matching-count');
    if (matchBadge) matchBadge.hidden = !counts || counts.matching === counts.total;
    const empty = requireId('image-grid-empty');
    empty.hidden = source.length > 0;
    empty.textContent = counts?.total === 0 ? 'No images yet: Import adds some.' : 'No images match.';
    showPosition();
}

function showPosition(): void {
    const position = requireId('image-position');
    position.textContent = currentImageIndex >= 0
        ? `${(currentImageIndex + 1).toLocaleString()} / ${source.length.toLocaleString()}`
        : `${source.length.toLocaleString()} images`;
}

/** Open the image at an index in the editor. */
function currentSortToken(): string | null {
    if (columnSort) return columnSort.dir === 'asc' ? `col:${columnSort.key}` : `-col:${columnSort.key}`;
    return sortOrder;
}

/** The sort token to save and write to the URL, base orders (name, -id) included. */
function currentViewSort(): string | null {
    const token = currentSortToken();
    if (token) return token;
    const order = source?.filter.order;
    return order && isBaseOrder(order) ? order : null;
}

function isBaseOrder(value: string): value is 'id' | '-id' | 'name' | '-name' {
    return value === 'id' || value === '-id' || value === 'name' || value === '-name';
}

export async function showImage(index: number): Promise<void> {
    if (index < 0 || index >= source.length) return;
    const image = await source.at(index);
    if (!image) return;
    // Set now rather than when the photo has loaded, so a quick run of
    // arrow presses walks on from here.
    setCurrentImageIndex(index);
    if (!(await selectImage(image.url, index))) return;
    startVisit(image.filename);
    if (media === 'scene') {
        // Scenes are tens of megabytes: start on the next while this one is looked at.
        // A prefetch that fails costs nothing: the scene loads when opened.
        source.at(index + 1).then((next) => next && prefetchScene(next.filename)).catch(() => {});
    }
    strip.scrollToIndex(index);
    strip.refresh();
    grid.refresh();
    showPosition();
}

/** What the browser knows of the image open in the editor. */
export function currentImageSummary(): Promise<ImageSummary | undefined> {
    return currentImageIndex < 0 ? Promise.resolve(undefined) : source.at(currentImageIndex);
}

/** Whether there is an image that far from the one in view. */
export const canStepImage = (delta: number): boolean =>
    currentImageIndex + delta >= 0 && currentImageIndex + delta < source.length;

/** The next or previous image, from wherever the editor is. */
export function stepImage(delta: number): void {
    void showImage(currentImageIndex + delta);
}

/** Reflect a save, or any change of an image's status, everywhere it is shown. */
export function setImageStatus(filename: string, done: boolean, preannotated: boolean): void {
    patchImage(filename, { annotated: done, predicted: preannotated, reviewed: done });
}

/** Change what the browser shows of one image, without reading its page again. */
export function patchImage(filename: string, change: Partial<ImageSummary>): void {
    source.update(filename, change);
    grid.refresh();
    strip.refresh();
}

/** Where an image is in the list as filtered now; null when the filter leaves it out. */
export function imageIndex(filename: string): Promise<number | null> {
    return source.indexOf(filename);
}

let applySegment: (segment: HTMLButtonElement) => Promise<void> = () => Promise.resolve();

/** Show a filter's segment, as a click on it does, once its images are counted. */
export function chooseSegment(segment: HTMLButtonElement): Promise<void> {
    return applySegment(segment);
}

/** Re-read counts and pages, after an import, a delete, or a change made elsewhere. */
export function reloadImages(): Promise<void> {
    return source.reload();
}

export function imageCounts(): ImageCounts | null {
    return source.counts;
}

export function selectedImageUrls(): string[] {
    return [...selection.values()];
}

/** Selected image filenames, in selection order. */
export function selectedFilenames(): string[] {
    return [...selection.keys()];
}

/** The browser's whole current filter as one structured tree, for "bulk actions on all matching". */
export function bulkSelection(): { filter: FilterGroup | null; queue: QueueKind | null } {
    const rules: Array<FilterRule | FilterGroup> = [];
    if (ruleFilter) {
        if (ruleFilter.op === 'and') rules.push(...ruleFilter.rules);
        else rules.push(ruleFilter);
    }
    const query = source.filter;
    if (query.status) rules.push({ key: 'status', op: 'eq', value: query.status });
    if (query.search) rules.push({ key: 'filename', op: 'contains', value: query.search });
    if (query.text) rules.push({ key: 'text', op: 'contains', value: query.text });
    for (const [key, entries] of columnFilters) {
        for (const entry of entries) {
            if (entry.value !== '') {
                rules.push({ key: 'col', column: key, op: entry.op as FilterOp, value: entry.value });
            }
        }
    }
    return { filter: rules.length ? { op: 'and', rules } : null, queue: query.queue ?? null };
}

export function clearSelection(): void {
    selection.clear();
    onSelectionChange();
    grid.refresh();
}

function toggle(image: ImageSummary, on: boolean): void {
    if (on) selection.set(image.filename, image.url);
    else selection.delete(image.filename);
    onSelectionChange();
}

/** The Columns menu: show, hide and drag columns, cards per row, reset. */
let renderColumnMenu: () => void = () => {};

function initColumnMenu(current: () => GridView, change: (view: GridView) => void, columnCount: () => number,
                        project: string): void {
    initPopover(requireId('columns-popover'));
    const list = requireId<HTMLUListElement>('columns-list');
    const search = requireId<HTMLInputElement>('columns-search');
    const perRow = requireId<HTMLOutputElement>('per-row');
    let dragged: string | null = null;

    const keys = (order: GridColumn[], on: (column: GridColumn) => boolean) => order.filter(on).map((c) => c.key);
    renderColumnMenu = () => {
        const order = menuOrder(shown);
        const needle = search.value.trim().toLowerCase();
        const item = (column: GridColumn) => {
            const box = h('input', {
                type: 'checkbox', checked: shown.includes(column), disabled: column.locked, 'data-key': column.key,
            });
            return h('li', {
                class: column.locked ? 'is-locked' : '', draggable: 'true', 'data-key': column.key,
                hidden: Boolean(needle) && !column.label.toLowerCase().includes(needle),
            }, h('span', { class: 'vb-grip', 'aria-hidden': 'true' }, '⋮⋮'),
            h('label', {}, h('span', { class: 'vf-switch vf-switch--sm' }, box, h('span', {})), column.label));
        };
        const builtins = order.filter((column) => !column.custom);
        const customs = order.filter((column) => column.custom);
        const all = allColumns();
        const sections: HTMLElement[] = [
            h('li', { class: 'vb-columns__group' },
                h('span', {}, `Built-in · ${builtins.length}`)),
            ...builtins.map(item),
        ];
        if (customs.length || customColumns().length) {
            sections.push(
                h('li', { class: 'vb-columns__group' },
                    h('span', {}, `Custom · ${customColumns().length} of 10`),
                    h('a', { href: `/projects/${encodeURIComponent(project)}/settings#tasks`, class: 'vb-columns__manage' }, 'Manage')),
                ...customs.map(item));
        } else {
            sections.push(h('li', { class: 'vb-columns__group' },
                h('span', {}, 'Custom · 0 of 10'),
                h('a', { href: `/projects/${encodeURIComponent(project)}/settings#tasks`, class: 'vb-columns__manage' }, 'Manage')));
        }
        list.replaceChildren(...sections);
        requireId('columns-count').textContent = `${shown.length}/${all.length}`;
        perRow.textContent = view.per_row === null ? 'Auto' : String(view.per_row);
        requireId('per-row-row').hidden = asList;
    };
    list.addEventListener('change', (event) => {
        const box = event.target as HTMLInputElement;
        const order = menuOrder(shown);
        const on = (column: GridColumn) => column.key === box.dataset.key ? box.checked : shown.includes(column);
        change({ ...current(), columns: keys(order, on) });
    });
    list.addEventListener('dragstart', (event) => {
        const target = event.target as HTMLElement;
        dragged = target.closest<HTMLElement>('li[data-key]')?.dataset.key ?? null;
    });
    list.addEventListener('dragover', (event) => event.preventDefault());
    list.addEventListener('drop', (event) => {
        event.preventDefault();
        const target = (event.target as HTMLElement).closest<HTMLElement>('li[data-key]')?.dataset.key;
        if (!dragged || !target || dragged === target) return;
        const order = menuOrder(shown).filter((column) => column.key !== dragged);
        const moved = allColumns().find((column) => column.key === dragged);
        if (!moved) return;
        const at = order.findIndex((column) => column.key === target);
        if (at >= 0) order.splice(at, 0, moved);
        dragged = null;
        change({ ...current(), columns: keys(order, (column) => shown.includes(column)) });
    });
    search.addEventListener('input', () => renderColumnMenu());
    const step = (delta: number) => {
        const from = view.per_row ?? columnCount();
        change({ ...current(), per_row: Math.min(12, Math.max(2, from + delta)) });
    };
    requireId('per-row-less').addEventListener('click', () => step(-1));
    requireId('per-row-more').addEventListener('click', () => step(1));
    requireId('columns-reset').addEventListener('click', () => change({ columns: [], per_row: null }));
}

export function initImageBrowser(
    project: string,
    openInEditor: (index: number) => void,
    selectionChanged: (count: number) => void,
): void {
    source = new ImageSource(project, () => {
        showCounts();
        grid.refresh();
        strip.refresh();
    });
    onSelectionChange = () => selectionChanged(selection.size);

    const gridElement = requireId('image-grid');
    asList = preferences.browser_layout === 'list';
    grid = new VirtualGrid(gridElement, asList ? LIST : cardLayout(), () => source.length, gridCell, fillGrid);
    gridElement.prepend(h('div', { class: 'vb-head', id: 'image-grid-head' }));
    gridElement.addEventListener('click', (event) => {
        const index = grid.indexOf(event.target);
        if (index < 0) return;
        if (event.target instanceof HTMLInputElement) {
            const image = source.get(index);
            if (!image) return;
            toggle(image, event.target.checked);
        } else {
            // A cell still loading its page opens too: the editor waits for that page.
            openInEditor(index);
        }
        grid.refresh();
    });

    const stripElement = requireId('image-strip');
    strip = new VirtualGrid(stripElement, STRIP, () => source.length, stripCell, fillStrip);
    stripElement.addEventListener('click', (event) => {
        const index = strip.indexOf(event.target);
        if (index >= 0) void showImage(index);
    });

    // The browser opens as the person's preferences say; the toggle changes
    // only this visit. Columns and cards per row are the project's saved view.
    const relayout = () => {
        gridElement.classList.toggle('is-list', asList);
        setPicked(requireId('grid-toggle-btn'), !asList);
        setPicked(requireId('list-toggle-btn'), asList);
        renderHeader(gridElement);
        grid.rebuild(asList ? LIST : cardLayout());
        renderColumnMenu();
    };
    const setLayout = (list: boolean) => {
        asList = list;
        relayout();
    };
    let saveTimer = 0;
    const saveView = () => {
        window.clearTimeout(saveTimer);
        saveTimer = window.setTimeout(() => {
            view = { ...view, filter: ruleFilter, sort: currentViewSort() };
            api.images.saveGridView(project, view).catch((error: Error) => {
                console.error('Could not save the grid layout:', error.message);
            });
        }, SAVE_VIEW_DELAY_MS);
    };
    const changeView = (next: GridView) => {
        view = next;
        shown = shownColumns(view.columns);
        relayout();
        saveView();
    };
    const persist = () => {
        view = { ...view, filter: ruleFilter, sort: currentViewSort() };
        saveView();
    };
    persistView = persist;
    initColumnMenu(() => view, changeView, () => grid.columnCount, project);
    relayout();
    onPreferencesChange(relayout);
    requireId('grid-toggle-btn').addEventListener('click', () => setLayout(false));
    requireId('list-toggle-btn').addEventListener('click', () => setLayout(true));

    const filterChanged = () => {
        selection.clear();
        onSelectionChange();
        gridElement.scrollTop = 0;
        return source.reload();
    };
    columnQueryChanged = () => { void filterChanged(); };

    const order = requireId<HTMLSelectElement>('image-order');
    const search = requireId<HTMLInputElement>('image-search');
    const textSearch = document.getElementById('text-search') as HTMLInputElement | null;

    const applySortToken = (token: string | null): void => {
        columnSort = null;
        sortOrder = null;
        if (!token) {
            order.value = 'id';
            refreshSelect(order);
            source.filter = { ...source.filter, order: 'id', sort: undefined };
            return;
        }
        if (token.startsWith('col:') || token.startsWith('-col:') || token.startsWith('col:-')) {
            const descending = token.startsWith('-') || token.startsWith('col:-');
            const key = token.startsWith('col:-') ? token.slice(5) : token.startsWith('-col:') ? token.slice(5) : token.slice(4);
            columnSort = { key, dir: descending ? 'desc' : 'asc' };
            order.value = 'id';
            refreshSelect(order);
            source.filter = { ...source.filter, order: 'id', sort: token };
            return;
        }
        if (isBaseOrder(token)) {
            order.value = token;
            refreshSelect(order);
            source.filter = { ...source.filter, order: token as ImageOrder, sort: undefined };
            return;
        }
        sortOrder = token;
        if ([...order.options].some((option) => option.value === token)) order.value = token;
        refreshSelect(order);
        source.filter = { ...source.filter, order: 'id', sort: token };
    };

    writeUrl = () => {
        const params = new URLSearchParams(window.location.search);
        const set = (key: string, value: string | null): void => {
            if (value) params.set(key, value);
            else params.delete(key);
        };
        set('filter', ruleFilter && ruleFilter.rules.length ? JSON.stringify(ruleFilter) : null);
        set('sort', currentViewSort());
        const active = document.querySelector<HTMLElement>('#status-filter [data-status].is-active');
        const status = active?.dataset.status;
        const queue = active?.dataset.queue;
        set('status', status && status !== 'all' ? status : null);
        set('queue', queue ?? null);
        set('search', search.value.trim() || null);
        set('text', textSearch?.value.trim() || null);
        const query = params.toString();
        window.history.replaceState(null, '', `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`);
    };

    const filterBuilder: FilterBuilder = createFilterBuilder({
        onChange: (tree) => {
            ruleFilter = tree;
            persist();
            writeUrl();
            void filterChanged();
        },
    });

    const url = new URLSearchParams(window.location.search);
    const urlFilter = url.get('filter');
    const urlSort = url.get('sort');
    if (urlFilter) {
        try {
            const parsed = JSON.parse(urlFilter) as FilterGroup;
            if (parsed && Array.isArray(parsed.rules)) ruleFilter = parsed;
        } catch (error) {
            console.error('Ignoring the filter in the URL:', error);
        }
    }
    if (url.get('search')) {
        search.value = url.get('search') ?? '';
        source.filter = { ...source.filter, search: search.value.trim() };
    }
    if (textSearch && url.get('text')) {
        textSearch.value = url.get('text') ?? '';
        source.filter = { ...source.filter, text: textSearch.value.trim() };
    }
    if (url.get('status') || url.get('queue')) {
        const status = url.get('status') ?? 'all';
        const queue = url.get('queue');
        const button = queryAll<HTMLButtonElement>('#status-filter [data-status]')
            .find((candidate) => candidate.dataset.status === status && (candidate.dataset.queue ?? null) === queue);
        if (button) {
            queryAll('#status-filter [data-status]').forEach((b) => setPicked(b, b === button));
            source.filter = {
                ...source.filter,
                status: status === 'all' ? undefined : status as ImageStatus,
                queue: (queue ?? undefined) as QueueKind | undefined,
            };
        }
    }

    void (async () => {
        try {
            const schema: ProjectSchemaDocument = await api.schema.get(project);
            schemaFields = schema.fields;
            setCustomColumns(schema.columns, schema.fields);
            filterBuilder.setSchema(schema);
            source.filter = { ...source.filter, columns: schema.columns.map((column) => column.key) };
        } catch (error) {
            console.error('Could not load the project schema:', error);
        }
        try {
            view = await api.images.gridView(project);
        } catch (error) {
            console.error('Could not load the grid layout:', error);
        }
        if (!urlFilter && view.filter && typeof view.filter === 'object' && Array.isArray((view.filter as FilterGroup).rules)) {
            ruleFilter = view.filter as FilterGroup;
        }
        filterBuilder.setTree(ruleFilter);
        if (urlSort !== null) applySortToken(urlSort);
        else applySortToken(view.sort ?? null);
        shown = shownColumns(view.columns);
        relayout();
        renderFilterChips();
        await source.reload();
    })();
    applySegment = (button) => {
        queryAll('#status-filter [data-status]').forEach((b) => setPicked(b, b === button));
        // "My queue" and "Needs review" narrow to what the signed-in person's queue holds.
        const status = button.dataset.status;
        const queue = button.dataset.queue as QueueKind | undefined;
        source.filter = { ...source.filter, status: status === 'all' ? undefined : status as ImageStatus, queue };
        writeUrl();
        return filterChanged();
    };
    queryAll<HTMLButtonElement>('#status-filter [data-status]').forEach((button) => {
        button.addEventListener('click', () => void applySegment(button));
    });
    let searchTimer = 0;
    search.addEventListener('input', () => {
        window.clearTimeout(searchTimer);
        searchTimer = window.setTimeout(() => {
            source.filter = { ...source.filter, search: search.value.trim() || undefined };
            writeUrl();
            void filterChanged();
        }, SEARCH_DELAY_MS);
    });
    let textTimer = 0;
    if (textSearch) {
        textSearch.addEventListener('input', () => {
            window.clearTimeout(textTimer);
            textTimer = window.setTimeout(() => {
                source.filter = { ...source.filter, text: textSearch.value.trim() || undefined };
                writeUrl();
                void filterChanged();
            }, SEARCH_DELAY_MS);
        });
    }
    order.addEventListener('change', () => {
        columnSort = null;
        sortOrder = null;
        const value = order.value;
        if (isBaseOrder(value)) {
            source.filter = { ...source.filter, order: value, sort: undefined };
        } else {
            sortOrder = value;
            source.filter = { ...source.filter, order: 'id', sort: value };
        }
        persist();
        writeUrl();
        void filterChanged();
        renderHeader(gridElement);
    });

    requireId('select-all-btn').addEventListener('change', async (event) => {
        const box = event.target as HTMLInputElement;
        if (!box.checked) {
            clearSelection();
            return;
        }
        box.disabled = true;
        try {
            for (const image of await source.collect(SELECT_ALL_LIMIT)) selection.set(image.filename, image.url);
        } finally {
            box.disabled = false;
        }
        onSelectionChange();
        grid.refresh();
    });

    requireId<HTMLFormElement>('image-jump').addEventListener('submit', async (event) => {
        event.preventDefault();
        const input = requireId<HTMLInputElement>('image-jump-input');
        const name = input.value.trim();
        if (!name) return;
        const index = await source.indexOf(name);
        input.classList.toggle('is-invalid', index === null);
        if (index !== null) await showImage(index);
    });
}
