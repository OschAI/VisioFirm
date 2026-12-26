/** What is over the grid: the segments, the searches, the sort, select all, the way to an image by its name; and the address. */
import { byId, queryAll, requireId, setPicked } from '../../core/dom.js';
import type { ImageStatus, QueueKind } from '../../core/types.js';
import { refreshSelect } from '../../ui/select.js';
import { notifyError } from '../../ui/tray.js';
import { ranksImages } from './filterRules.js';
import { BEST_FIRST, changeFilters, filters, isFilterGroup, setFilters, sortFrom } from './filters.js';
import { showImage } from './opening.js';
import { clearSelection, selectedFilenames, selectImages } from './selection.js';
import { collectImages, imageIndex } from './source.js';

/** "Select all" stops here: bulk actions on more go through filters, not a checkbox. */
const SELECT_ALL_LIMIT = 10_000;
const SEARCH_DELAY_MS = 250;

const STATUSES: readonly ImageStatus[] = ['done', 'pre_annotated', 'unannotated'];
const QUEUES: readonly QueueKind[] = ['annotate', 'review'];
const segments = (): HTMLButtonElement[] => queryAll<HTMLButtonElement>('#status-filter [data-status]');

/** What a segment narrows to; "My queue" and "Needs review" to what the signed-in person's queue holds. */
const segmentOf = ({ dataset }: HTMLElement) => ({
    status: STATUSES.find((status) => status === dataset.status) ?? null,
    queue: QUEUES.find((queue) => queue === dataset.queue) ?? null,
});

/** In the sort menu only while a filter finds images by their likeness. */
const bestMatch = new Option('Best match', BEST_FIRST);

/** What was typed stays as it was typed: only another search is put in its place. */
function showSearch(id: string, wanted: string): void {
    const field = byId<HTMLInputElement>(id);
    if (field && field.value.trim() !== wanted) field.value = wanted;
}

/** Show what is asked for: the segment, the searches and the sort. */
export function showFilters(): void {
    showSearch('image-search', filters.search);
    showSearch('text-search', filters.text);
    for (const segment of segments()) {
        const { status, queue } = segmentOf(segment);
        setPicked(segment, status === filters.status && queue === filters.queue);
    }
    const order = requireId<HTMLSelectElement>('image-order');
    if (!ranksImages(filters.rules)) bestMatch.remove();
    else if (!bestMatch.isConnected) order.prepend(bestMatch);
    order.value = [...order.options].some(({ value }) => value === filters.sort) ? filters.sort : 'id';
    refreshSelect(order);
}

/** Show a filter's segment, as a click on it does, once its images are counted. */
export const chooseSegment = (segment: HTMLButtonElement): Promise<void> => changeFilters(segmentOf(segment));

/** Take the filter, the searches and the sort of the page's address. */
export function readAddress(): void {
    const address = new URLSearchParams(location.search);
    const given = address.get('filter');
    if (given) {
        try {
            const rules: unknown = JSON.parse(given);
            if (!isFilterGroup(rules)) throw new Error('it is not a filter');
            setFilters({ rules });
        } catch (error) {
            console.error('Ignoring the filter in the URL:', error);
        }
    }
    setFilters({
        search: address.get('search')?.trim() ?? '',
        text: (byId('text-search') && address.get('text')?.trim()) ?? '',
    });
    const sort = address.get('sort');
    if (sort) setFilters({ sort: sortFrom(sort) });
    const queue = address.get('queue');
    const segment = segments().find(({ dataset }) =>
        dataset.status === (address.get('status') ?? 'all') && (dataset.queue ?? null) === queue);
    if (segment) setFilters(segmentOf(segment));
    showFilters();
}

/** Write what is asked for into the page's address, for a link or a reload. */
export function writeAddress(): void {
    const address = new URL(location.href);
    const { rules, sort, status, queue, search, text } = filters;
    const values = { filter: rules?.rules.length ? JSON.stringify(rules) : null, sort, status, queue, search, text };
    for (const [key, value] of Object.entries(values)) {
        if (value) address.searchParams.set(key, value);
        else address.searchParams.delete(key);
    }
    history.replaceState(null, '', address);
}

function initSearch(field: HTMLInputElement, key: 'search' | 'text'): void {
    let timer = 0;
    field.addEventListener('input', () => {
        window.clearTimeout(timer);
        timer = window.setTimeout(() => { void changeFilters({ [key]: field.value.trim() }); }, SEARCH_DELAY_MS);
    });
}

async function selectAll(box: HTMLInputElement): Promise<void> {
    if (!box.checked) {
        clearSelection();
        return;
    }
    box.disabled = true;
    try {
        const images = await collectImages(SELECT_ALL_LIMIT);
        // Filtered anew meanwhile: these are not the images shown.
        if (images) selectImages(images);
    } catch (error) {
        box.checked = selectedFilenames().length > 0;
        notifyError('Could not select the images', error);
    } finally {
        box.disabled = false;
    }
}

async function jump(input: HTMLInputElement, name = input.value.trim()): Promise<void> {
    if (!name) return;
    try {
        const index = await imageIndex(name);
        input.classList.toggle('is-invalid', index === null);
        if (index !== null) await showImage(index);
    } catch (error) {
        notifyError(`Could not look for ${name}`, error, { retry: () => void jump(input, name) });
    }
}

export function initToolbar(): void {
    segments().forEach((segment) => segment.addEventListener('click', () => void chooseSegment(segment)));
    initSearch(requireId<HTMLInputElement>('image-search'), 'search');
    const textSearch = byId<HTMLInputElement>('text-search');
    if (textSearch) initSearch(textSearch, 'text');
    const order = requireId<HTMLSelectElement>('image-order');
    order.addEventListener('change', () => void changeFilters({ sort: order.value }));
    const all = requireId<HTMLInputElement>('select-all-btn');
    all.addEventListener('change', () => void selectAll(all));
    const input = requireId<HTMLInputElement>('image-jump-input');
    requireId('image-jump').addEventListener('submit', (event) => {
        event.preventDefault();
        void jump(input);
    });
}
