/** The grid's buttons for the images selected in it: how many they are, delete and download. */
import { api } from '../core/api.js';
import { byId, plural, requireId } from '../core/dom.js';
import { clearSelection, selectedImageUrls } from '../project/browser/selection.js';
import { reloadImages } from '../project/browser/source.js';
import { vfConfirm } from '../ui/dialog.js';
import { downloadInTray } from '../ui/downloads.js';
import { notify, notifyError } from '../ui/tray.js';
import { filenameOf, projectName } from './state/page.js';

/** The buttons follow how many images are selected. */
export function showSelected(count: number): void {
    for (const id of ['download-btn', 'delete-images-btn', 'assign-btn']) {
        const button = byId<HTMLButtonElement>(id);
        if (button) button.disabled = count === 0;
    }
    requireId<HTMLInputElement>('select-all-btn').checked = count > 0;
    requireId('selection-count').textContent = count ? `${count.toLocaleString()} selected` : 'Select all';
}

async function deleteSelectedImages(): Promise<void> {
    const imageUrls = selectedImageUrls();
    const names = imageUrls.map(filenameOf);
    const confirmed = await vfConfirm({
        title: `Delete ${plural(names.length, 'image')}?`,
        body: 'Their annotations and suggestions go too. A version tag keeps a copy if you made one.',
        items: names,
        confirm: `Delete ${plural(names.length, 'image')}`,
        danger: true,
    });
    if (!confirmed) return;
    try {
        await api.images.remove(projectName, imageUrls);
        clearSelection();
        await reloadImages();
        notify({ tone: 'ok', title: `Deleted ${plural(names.length, 'image')}` });
    } catch (error) {
        notifyError('Could not delete the images', error);
    }
}

function downloadSelected(): void {
    const filenames = selectedImageUrls().map(filenameOf);
    void downloadInTray({
        title: `Preparing ${plural(filenames.length, 'image')}`,
        done: `${plural(filenames.length, 'image')} ready`,
        noun: 'Download',
        fallbackName: `${projectName}_images.zip`,
        request: (signal) => api.images.archive(projectName, filenames, signal),
    });
}

export function initSelectedImages(): void {
    byId('delete-images-btn')?.addEventListener('click', () => void deleteSelectedImages());
    byId('download-btn')?.addEventListener('click', downloadSelected);
}
