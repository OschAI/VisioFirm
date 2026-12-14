import { api } from './api.js';
import { query, queryAll, requireId } from './dom.js';
import { currentImageIndex, setCurrentImageIndex, setupType } from './globals.js';
import { selectImage } from './imageHandling.js';
import { onPreferencesChange, preferences, type Preferences } from './preferences.js';
import type { ImageCounts, ImageOrder, ImageQuery, ImageStatus, ImageSummary } from './types.js';
import { VirtualGrid, type GridLayout } from './virtualGrid.js';
import { prefetchScene } from './viewModes.js';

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

/** The grid at each thumbnail size a person can pick in their preferences. */
const GRID: Record<Preferences['thumbnail_size'], GridLayout> = {
    small: { minWidth: 130, rowHeight: 160, gap: 10 },
    medium: { minWidth: 180, rowHeight: 214, gap: 14 },
    large: { minWidth: 260, rowHeight: 296, gap: 16 },
};
const LIST: GridLayout = { minWidth: 10_000, rowHeight: 56, gap: 0 };
const STRIP: GridLayout = { minWidth: 10_000, rowHeight: 76, gap: 6 };

const STATUS_LABEL: Record<ImageStatus, string> = {
    done: 'Annotated',
    pre_annotated: 'To review',
    unannotated: 'Not annotated',
};

function statusOf(image: ImageSummary): ImageStatus {
    if (image.annotated || image.reviewed) return 'done';
    return image.predicted ? 'pre_annotated' : 'unannotated';
}

/** The images matching the current filter, fetched by page on demand. */
class ImageSource {
    filter: ImageQuery = { order: 'id' };
    counts: ImageCounts | null = null;
    private pages = new Map<number, ImageSummary[]>();
    /** The cursor that starts page n, learned from page n - 1. */
    private cursors = new Map<number, string>();
    private loading = new Map<number, Promise<void>>();
    private generation = 0;

    constructor(private readonly project: string, private readonly changed: () => void) {}

    get length(): number {
        return this.counts?.matching ?? 0;
    }

    async reload(): Promise<void> {
        const generation = ++this.generation;
        const counts = await api.images.counts(this.project, this.filter);
        if (generation !== this.generation) return;
        this.counts = counts;
        this.pages.clear();
        this.cursors.clear();
        this.loading.clear();
        this.changed();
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
        }).catch((error: Error) => {
            console.error(`Could not load images ${page * PAGE_SIZE}+:`, error.message);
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

function cell(withCheckbox: boolean): () => HTMLElement {
    return () => {
        const element = document.createElement('div');
        element.className = 'vb-cell';
        element.innerHTML = `${withCheckbox ? '<input type="checkbox" class="vb-check" aria-label="Select">' : ''}`
            + '<span class="vb-index"></span><img class="vb-thumb" alt="" decoding="async">'
            + '<span class="vb-name"></span><span class="vb-status"></span><span class="vb-annotator"></span>';
        return element;
    };
}

function fill(element: HTMLElement, index: number): void {
    const image = source.get(index);
    const img = query<HTMLImageElement>('.vb-thumb', element);
    element.classList.toggle('is-loading', !image);
    element.classList.toggle('is-current', index === currentImageIndex);
    query('.vb-index', element).textContent = String(index + 1);
    if (!image) {
        img.removeAttribute('src');
        query('.vb-name', element).textContent = '';
        query('.vb-status', element).textContent = '';
        query('.vb-annotator', element).textContent = '';
        source.ensure(index, index);
        return;
    }
    if (img.getAttribute('src') !== image.thumbnail) img.src = image.thumbnail;
    const status = statusOf(image);
    element.title = image.filename;
    element.dataset.status = status;
    element.classList.toggle('is-selected', selection.has(image.filename));
    query('.vb-name', element).textContent = image.filename;
    query('.vb-status', element).textContent = STATUS_LABEL[status];
    query('.vb-annotator', element).textContent = image.annotator ?? '';
    const check = element.querySelector<HTMLInputElement>('.vb-check');
    if (check) check.checked = selection.has(image.filename);
}

function showCounts(): void {
    const counts = source.counts;
    queryAll('[data-count]').forEach((badge) => {
        const value = counts?.[badge.dataset.count as keyof ImageCounts];
        badge.textContent = value === undefined ? '' : value.toLocaleString();
    });
    requireId('image-grid-empty').hidden = source.length > 0;
    showPosition();
}

function showPosition(): void {
    const position = requireId('image-position');
    position.textContent = currentImageIndex >= 0
        ? `${(currentImageIndex + 1).toLocaleString()} / ${source.length.toLocaleString()}`
        : `${source.length.toLocaleString()} images`;
}

/** Open the image at an index in the editor. */
export async function showImage(index: number): Promise<void> {
    if (index < 0 || index >= source.length) return;
    const image = await source.at(index);
    if (!image) return;
    // Set now rather than when the photo has loaded, so a quick run of
    // arrow presses walks on from here.
    setCurrentImageIndex(index);
    await selectImage(image.url, index);
    if (setupType === '3D Scene') {
        // Scenes are tens of megabytes: start on the next while this one is looked at.
        // A prefetch that fails costs nothing: the scene loads when opened.
        source.at(index + 1).then((next) => next && prefetchScene(next.filename)).catch(() => {});
    }
    strip.scrollToIndex(index);
    strip.refresh();
    grid.refresh();
    showPosition();
}

/** The next or previous image, from wherever the editor is. */
export function stepImage(delta: number): void {
    void showImage(currentImageIndex + delta);
}

/** Reflect a save, or any change of an image's status, everywhere it is shown. */
export function setImageStatus(filename: string, done: boolean, preannotated: boolean): void {
    source.update(filename, { annotated: done, predicted: preannotated, reviewed: done });
    grid.refresh();
    strip.refresh();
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
    grid = new VirtualGrid(gridElement, GRID[preferences.thumbnail_size], () => source.length, cell(true), fill);
    gridElement.addEventListener('click', (event) => {
        const index = grid.indexOf(event.target);
        const image = source.get(index);
        if (!image) return;
        if (event.target instanceof HTMLInputElement) toggle(image, event.target.checked);
        else openInEditor(index);
        grid.refresh();
    });

    const stripElement = requireId('image-strip');
    strip = new VirtualGrid(stripElement, STRIP, () => source.length, cell(false), fill);
    stripElement.addEventListener('click', (event) => {
        const index = strip.indexOf(event.target);
        if (index >= 0) void showImage(index);
    });

    // The browser opens as the person's preferences say; the toggle changes
    // only this visit.
    let list = preferences.browser_layout === 'list';
    const setLayout = (asList: boolean) => {
        list = asList;
        gridElement.classList.toggle('is-list', list);
        requireId('grid-toggle-btn').classList.toggle('is-active', !list);
        requireId('list-toggle-btn').classList.toggle('is-active', list);
        grid.setLayout(list ? LIST : GRID[preferences.thumbnail_size]);
    };
    setLayout(list);
    onPreferencesChange(() => setLayout(list));
    requireId('grid-toggle-btn').addEventListener('click', () => setLayout(false));
    requireId('list-toggle-btn').addEventListener('click', () => setLayout(true));

    const filterChanged = () => {
        selection.clear();
        onSelectionChange();
        gridElement.scrollTop = 0;
        void source.reload();
    };
    queryAll<HTMLButtonElement>('#status-filter [data-status]').forEach((button) => {
        button.addEventListener('click', () => {
            queryAll('#status-filter [data-status]').forEach((b) => b.classList.toggle('is-active', b === button));
            const status = button.dataset.status;
            source.filter = { ...source.filter, status: status === 'all' ? undefined : status as ImageStatus };
            filterChanged();
        });
    });
    let searchTimer = 0;
    const search = requireId<HTMLInputElement>('image-search');
    search.addEventListener('input', () => {
        window.clearTimeout(searchTimer);
        searchTimer = window.setTimeout(() => {
            source.filter = { ...source.filter, search: search.value.trim() || undefined };
            filterChanged();
        }, SEARCH_DELAY_MS);
    });
    const order = requireId<HTMLSelectElement>('image-order');
    order.addEventListener('change', () => {
        source.filter = { ...source.filter, order: order.value as ImageOrder };
        filterChanged();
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

    void source.reload();
}
