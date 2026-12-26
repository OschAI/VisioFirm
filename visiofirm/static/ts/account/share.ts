/** Every Share button of a page, also one drawn later: `data-share` is the project's folder, `data-title` its name. */
import { loadPart } from '../core/loadPart.js';
import { notifyError } from '../ui/tray.js';

let opening = false;

async function open(folder: string, title: string): Promise<void> {
    if (opening) return;  // pressed twice
    opening = true;
    try {
        const { openShareDialog } = await loadPart(() => import('./shareDialog.js'));
        await openShareDialog(folder, title);
    } catch (error) {
        notifyError(`Could not share ${title}`, error, { retry: () => void open(folder, title) });
    } finally {
        opening = false;
    }
}

document.addEventListener('click', ({ target }) => {
    const button = target instanceof Element && target.closest<HTMLElement>('[data-share]');
    if (button) void open(button.dataset.share ?? '', button.dataset.title ?? '');
});
