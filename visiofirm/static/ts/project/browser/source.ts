import { api } from '../../core/api.js';
import { latest } from '../../core/latest.js';
import type { ImageCounts, ImageQuery, ImageSummary } from '../../core/types.js';
import { notifyError, type Note } from '../../ui/tray.js';
import { PROJECT, statusOf } from './columns.js';
import { imageQuery } from './filters.js';

/**
 * The images that match the filter, fetched by page on demand.
 *
 * Nothing holds the whole project: pages come as the views scroll to them,
 * into a bounded cache; filtering, sorting and search happen on the server.
 */

const PAGE_SIZE = 200;
/** Pages kept in memory: 40 x 200 = 8,000 images, the rest are dropped and re-fetched. */
const CACHED_PAGES = 40;

/** The images of one query, as counted once: what comes late for it stays in it, out of the next. */
interface Listing {
    query: ImageQuery;
    counts: ImageCounts;
    pages: Map<number, ImageSummary[]>;
    /** The cursor that starts page n, learned from page n - 1. */
    cursors: Map<number, string>;
    loading: Map<number, Promise<void>>;
}

/** The one the views show; null before the first is counted. */
let listing: Listing | null = null;
let changed: () => void = () => {};
const counted = latest();
let failure: Note | null = null;

/** Call `listener` whenever other images are there to show. */
export function followImages(listener: () => void): void {
    changed = listener;
}

export const imageCounts = (): ImageCounts | null => listing?.counts ?? null;

/** How many images match. */
export const matching = (): number => listing?.counts.matching ?? 0;

/** One notice for images that did not load, whatever asked for them. */
function failed(error: unknown, retry: () => void): void {
    failure?.close();
    failure = notifyError('Could not load the images', error, { retry });
    changed();
}

/** Whether nothing could be loaded so far. */
export const nothingLoaded = (): boolean => listing === null;

/** Re-read counts and pages, after another filter, an import, a delete, or a change made elsewhere. */
export async function reloadImages(): Promise<void> {
    const isLatest = counted.begin();
    const query = imageQuery();
    try {
        const counts = await api.images.counts(PROJECT, query);
        if (!isLatest()) return;
        listing = { query, counts, pages: new Map(), cursors: new Map(), loading: new Map() };
        changed();
    } catch (error) {
        if (isLatest()) failed(error, () => void reloadImages());
    }
}

/** Keep the cache bounded: drop the pages furthest from the one just loaded. */
function evict(pages: Listing['pages'], around: number): void {
    if (pages.size <= CACHED_PAGES) return;
    const far = [...pages.keys()].sort((a, b) => Math.abs(b - around) - Math.abs(a - around));
    for (const page of far.slice(0, pages.size - CACHED_PAGES)) pages.delete(page);
}

async function fetchPage(from: Listing, page: number): Promise<void> {
    const after = from.cursors.get(page);
    try {
        const result = await api.images.page(PROJECT, {
            ...from.query,
            limit: PAGE_SIZE,
            // Walking on from the previous page is an index seek; a jump
            // without its cursor falls back to an offset.
            ...(after ? { after } : { offset: page * PAGE_SIZE }),
        });
        from.pages.set(page, result.items);
        if (result.next_cursor) from.cursors.set(page + 1, result.next_cursor);
        evict(from.pages, page);
        if (from === listing) changed();
    } catch (error) {
        if (from === listing) failed(error, () => void load(from, page));
    } finally {
        from.loading.delete(page);
    }
}

function load(from: Listing, page: number): Promise<void> {
    if (page < 0 || page * PAGE_SIZE >= from.counts.matching || from.pages.has(page)) return Promise.resolve();
    const pending = from.loading.get(page) ?? fetchPage(from, page);
    if (!from.pages.has(page)) from.loading.set(page, pending);
    return pending;
}

const pageOf = (index: number): number => Math.floor(index / PAGE_SIZE);
const inHand = (from: Listing, index: number): ImageSummary | undefined => from.pages.get(pageOf(index))?.[index % PAGE_SIZE];

/** The image at an index, if its page is in hand; else that page is asked for. */
export function imageAt(index: number): ImageSummary | undefined {
    if (!listing) return undefined;
    const image = inHand(listing, index);
    if (!image) void load(listing, pageOf(index));
    return image;
}

/** The images in hand. */
export const loadedImages = (): ImageSummary[] => [...listing?.pages.values() ?? []].flat();

/** The image at an index, once its page is there. */
export async function fetchImage(index: number): Promise<ImageSummary | undefined> {
    const from = listing;
    if (!from) return undefined;
    await load(from, pageOf(index));
    return inHand(from, index);
}

/** Change what is known of an image, without reading its page again; false when its status is known to stay what it was. */
export function updateImage(filename: string, change: Partial<ImageSummary>): boolean {
    const known = loadedImages().filter((image) => image.filename === filename);
    const before = known.map(statusOf);
    // Another object, for whoever keeps something about the one before.
    for (const items of listing?.pages.values() ?? []) {
        items.forEach((image, at) => { if (image.filename === filename) items[at] = { ...image, ...change }; });
    }
    return !known.length || known.some((image, i) => statusOf({ ...image, ...change }) !== before[i]);
}

/** Images approved one after another are counted together. */
const RECOUNT_MS = 500;
/** Set while a count is to come, or under way; `again` when another status changed since it was asked for. */
let recounting = false;
let again = false;

/**
 * Count the images anew: some have another status. The list shown stays as it
 * is, with the images that match its filter no more: nobody loses their place.
 */
export async function recountImages(): Promise<void> {
    again = true;
    if (recounting) return;
    recounting = true;
    while (again) {
        await new Promise((resolve) => { setTimeout(resolve, RECOUNT_MS); });
        again = false;
        await recount();
    }
    recounting = false;
}

async function recount(): Promise<void> {
    const from = listing;
    if (!from) return;
    try {
        const counts = await api.images.counts(PROJECT, from.query);
        const { total, matching: listed } = from.counts;
        from.counts = { ...counts, total, matching: listed };
        if (from === listing) changed();
    } catch (error) {
        // The next change counts them again, and so does the next filter.
        console.warn('Could not count the images:', error);
    }
}

/** Where an image is in the list as filtered now; null when the filter leaves it out. */
export async function imageIndex(filename: string): Promise<number | null> {
    const from = listing;
    const { index } = await api.images.position(PROJECT, filename, from?.query ?? imageQuery());
    // Filtered anew meanwhile: its place is another one.
    return from === listing ? index : imageIndex(filename);
}

/** Up to `limit` matching images, page by page; null once other images are shown. */
export async function collectImages(limit: number): Promise<ImageSummary[] | null> {
    const from = listing;
    if (!from) return [];
    const isLatest = counted.watch();
    const out: ImageSummary[] = [];
    let after: string | undefined;
    while (out.length < Math.min(limit, from.counts.matching)) {
        const page = await api.images.page(PROJECT, { ...from.query, limit: Math.min(500, limit - out.length), after });
        if (!isLatest()) return null;
        out.push(...page.items);
        if (!page.next_cursor) break;
        after = page.next_cursor;
    }
    return out;
}
