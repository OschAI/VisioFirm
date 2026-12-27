/**
 * The image browser: the grid and list of the grid view, and the strip beside
 * the editor. The views are virtualised, so the DOM holds only the cells on
 * screen however many images there are.
 */
import { api } from '../../core/api.js';
import { h, queryAll, requireId, setPicked } from '../../core/dom.js';
import { onPreferencesChange } from '../../core/preferences.js';
import type { ImageSummary } from '../../core/types.js';
import { notifyError } from '../../ui/tray.js';
import { imageInAddress } from './address.js';
import { fillGrid, fillStrip, gridCell, gridLayout, markUnsaved, STRIP, stripCell } from './cells.js';
import { initColumnMenu, renderColumnMenu } from './columnMenu.js';
import { PROJECT, setCustomColumns } from './columns.js';
import { createFilterBuilder, type FilterBuilder } from './filterBuilder.js';
import { changeFilters, filters, followFilters, isFilterGroup, setFilters, sortFrom } from './filters.js';
import { fitTo, forgetFit } from './fit.js';
import { renderFilterChips, renderHeader, setItemFields } from './header.js';
import { lastOpen, openIn, showImage, type ImageEditor } from './opening.js';
import { clearSelection, followSelection, selectImages, unselect } from './selection.js';
import { followImages, imageAt, imageCounts, loadedImages, matching, nothingLoaded, recountImages, reloadImages, updateImage } from './source.js';
import { initToolbar, readAddress, showFilters, writeAddress } from './toolbar.js';
import { followView, keepView, showAsList, takeView, view } from './view.js';
import { VirtualGrid } from './virtualGrid.js';

/** The two views of the images: null until the browser is started. */
let views: { grid: VirtualGrid; strip: VirtualGrid } | null = null;

function refresh(): void {
    if (fitTo(loadedImages())) {
        renderHeader();
        views?.grid.rebuild(gridLayout());
    } else {
        views?.grid.refresh();
    }
    views?.strip.refresh();
}

function showCounts(): void {
    const counts = imageCounts();
    const values = new Map<string, number>(Object.entries(counts ?? {}));
    for (const badge of queryAll('[data-count]')) badge.textContent = values.get(badge.dataset.count ?? '')?.toLocaleString() ?? '';
    requireId('matching-count').hidden = !counts || counts.matching === counts.total;
    const empty = requireId('image-grid-empty');
    empty.hidden = matching() > 0;
    empty.textContent = nothingLoaded() ? 'The images could not be loaded.'
        : !counts ? 'Loading the images…'
        : counts.total === 0 ? 'No images yet: Import adds some.' : 'No images match.';
    showPosition();
}

function showPosition(): void {
    const total = matching().toLocaleString();
    requireId('image-position').textContent = lastOpen() >= 0 ? `${(lastOpen() + 1).toLocaleString()} / ${total}` : `${total} images`;
}

/** Change what the browser shows of one image, without reading its page again; with another status, the images are counted anew. */
export function patchImage(filename: string, change: Partial<ImageSummary>): void {
    if (updateImage(filename, change)) void recountImages();
    refresh();
}

/** Say in the strip which images have work that is not saved. */
export function showUnsaved(filenames: ReadonlySet<string>): void {
    if (markUnsaved(filenames)) views?.strip.refresh();
}

/** Reflect an approval, or the status an image was read with, everywhere it is shown. */
export function setImageStatus(filename: string, done: boolean, preannotated: boolean): void {
    patchImage(filename, { annotated: done, predicted: preannotated, reviewed: done });
}

/** Read the project's columns and the view a person left, then the images. */
async function openSaved(builder: FilterBuilder): Promise<void> {
    const [schema, saved] = await Promise.allSettled([api.schema.get(PROJECT), api.images.gridView(PROJECT)]);
    if (schema.status === 'fulfilled') {
        const { columns, fields } = schema.value;
        setCustomColumns(columns, fields);
        setItemFields(fields);
        builder.setSchema(schema.value);
        setFilters({ values: columns.map((column) => column.key) });
    }
    if (saved.status === 'fulfilled') {
        // What the address asks for, or what was chosen since, goes before what was saved; a link to an image asks for it.
        const { filter, sort } = saved.value;
        const restored = !filters.rules && imageInAddress() === null && isFilterGroup(filter);
        if (restored) setFilters({ rules: filter });
        // "id" is saved with every filter that has no order of its own: it says nothing of the filter in the address.
        const says = sort && (restored || sort !== 'id');
        if (says && !new URLSearchParams(location.search).has('sort')) setFilters({ sort: sortFrom(sort) });
    }
    builder.setTree(filters.rules);
    showFilters();
    takeView(saved.status === 'fulfilled' ? saved.value : { columns: view.chosen, per_row: view.perRow });
    renderFilterChips();
    const failure = [schema, saved].find((answer) => answer.status === 'rejected');
    if (failure) {
        notifyError('Could not load your view of the images', failure.reason, {
            body: 'They are shown without your columns, filter or sort.', retry: () => void openSaved(builder),
        });
    }
    await reloadImages();
}

function initGrid(editor: ImageEditor): VirtualGrid {
    const element = requireId('image-grid');
    const grid = new VirtualGrid(element, gridLayout(), matching, gridCell, fillGrid);
    element.prepend(h('div', { class: 'vb-head', id: 'image-grid-head' }));
    element.addEventListener('click', (event) => {
        const index = grid.indexOf(event.target);
        if (index < 0) return;
        if (!(event.target instanceof HTMLInputElement)) {
            // A cell still loading its page opens too: the editor waits for that page.
            editor.open(index);
            return;
        }
        const image = imageAt(index);
        if (image && event.target.checked) selectImages([image]);
        else if (image) unselect(image);
        else grid.refresh();
    });
    return grid;
}

function initStrip(): VirtualGrid {
    const element = requireId('image-strip');
    const strip = new VirtualGrid(element, STRIP, matching, stripCell, fillStrip);
    element.addEventListener('click', (event) => {
        const index = strip.indexOf(event.target);
        if (index >= 0) void showImage(index);
    });
    return strip;
}

/** Start it; resolves once the images are counted, or could not be. */
export function initImageBrowser(editor: ImageEditor, selectionChanged: (count: number) => void): Promise<void> {
    const grid = initGrid(editor);
    const strip = initStrip();
    views = { grid, strip };
    openIn(editor, (index) => {
        strip.scrollToIndex(index);
        refresh();
        showPosition();
    });
    followImages(() => {
        showCounts();
        refresh();
    });
    followSelection((count) => {
        selectionChanged(count);
        grid.refresh();
    });
    const builder = createFilterBuilder((rules) => void changeFilters({ rules }));
    followFilters((change) => {
        // The view keeps the filter and the sort; a segment, a search and a column's filter are for this visit.
        if ('rules' in change || 'sort' in change) keepView({ filter: filters.rules, sort: filters.sort });
        writeAddress();
        showFilters();
        renderFilterChips();
        renderHeader();
        clearSelection();
        requireId('image-grid').scrollTop = 0;
        forgetFit();
        return reloadImages();
    });
    const relayout = (): void => {
        fitTo(loadedImages());
        requireId('image-grid').classList.toggle('is-list', view.list);
        setPicked(requireId('grid-toggle-btn'), !view.list);
        setPicked(requireId('list-toggle-btn'), view.list);
        renderHeader();
        grid.rebuild(gridLayout());
        renderColumnMenu();
    };
    followView(relayout);
    onPreferencesChange(relayout);
    relayout();
    initColumnMenu(() => grid.columnCount);
    requireId('grid-toggle-btn').addEventListener('click', () => showAsList(false));
    requireId('list-toggle-btn').addEventListener('click', () => showAsList(true));
    initToolbar();
    readAddress();
    return openSaved(builder);
}
