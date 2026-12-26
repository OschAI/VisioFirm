/**
 * The image in the editor, in the page's address: a reload or a link opens it,
 * and Back and Forward go between the images and the editor. Going on to
 * another image replaces the one there, so Back leaves the editor at once.
 */
import { notify } from '../../ui/tray.js';
import { setFilters } from './filters.js';
import { renderFilterChips } from './header.js';
import { showImage } from './opening.js';
import { imageIndex, nothingLoaded, reloadImages } from './source.js';
import { showFilters } from './toolbar.js';

export const imageInAddress = (): string | null => new URLSearchParams(location.search).get('image');

/** Name the image that is in the editor now; none for the grid. */
export function putImageInAddress(name: string | null): void {
    const before = imageInAddress();
    if (name === before) return;
    const address = new URL(location.href);
    if (name === null) address.searchParams.delete('image');
    else address.searchParams.set('image', name);
    if (name === null || before === null) history.pushState(null, '', address);
    else history.replaceState(null, '', address);
}

/** The filter leaves the image out by now, as when it was annotated since: go on without the filter, for this visit. */
async function findAmongAll(name: string): Promise<number | null> {
    setFilters({ status: null, queue: null, search: '', text: '', rules: null, columns: new Map() });
    showFilters();
    renderFilterChips();
    await reloadImages();
    const index = await imageIndex(name);
    if (index === null) notify({ tone: 'warn', title: `${name} is not in this project`, body: 'It was deleted, or the link is of another project.' });
    else notify({ tone: 'info', title: 'All images are shown', body: `The filter leaves ${name} out.` });
    return index;
}

/** Open the image that the address names; false when there is none to open. */
export async function openAddressed(): Promise<boolean> {
    const name = imageInAddress();
    if (name === null || nothingLoaded()) return false;
    const index = await imageIndex(name) ?? await findAmongAll(name);
    // Back, or another image, was asked for meanwhile.
    if (index === null || imageInAddress() !== name) return index !== null;
    await showImage(index);
    return true;
}
