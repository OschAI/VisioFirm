import { requireId } from '../core/dom.js';
import { imageInAddress, openAddressed, putImageInAddress } from '../project/browser/address.js';
import { writeAddress } from '../project/browser/toolbar.js';
import { notifyError } from '../ui/tray.js';
import { filenameOf } from './state/page.js';
import { openPanelForTour } from './panels/side.js';
import { requestDraw } from './state/redraw.js';
import { lastOpen, showImage } from '../project/browser/opening.js';
import { closeTask } from './workflow.js';
import { stopVisit } from '../core/timeTracking.js';
import { panelReady } from './views/scenes.js';

/** Swap the grid view and the editor; only one is ever on screen. */
function show(editor: boolean): void {
    const grid = requireId('grid-view');
    const annotation = requireId('annotation-view');
    grid.classList.toggle('show', !editor);
    grid.classList.toggle('hide', editor);
    annotation.classList.toggle('show', editor);
    annotation.classList.toggle('hide', !editor);
    requestDraw();
}

const isEditorShown = (): boolean => requireId('annotation-view').classList.contains('show');

/** Open the editor on an image; without one, on the image last open, or the first. */
export function switchToAnnotationView(index = Math.max(0, lastOpen())): Promise<void> {
    show(true);
    return showImage(index);
}

/** The editor for a guided tour: an image in view, or a scene with its box panel beside it. */
export async function openEditorForTour(): Promise<void> {
    openPanelForTour();
    if (!isEditorShown()) await switchToAnnotationView();
    await panelReady();
}

/** The editor shows this image now: the address names it, and the filter it is stepped through with. */
export function nameInAddress(url: string): void {
    if (!isEditorShown()) return;
    putImageInAddress(filenameOf(url));
    writeAddress();
}

/** Show what the address asks for: the editor on its image, or the grid. */
async function followAddress(): Promise<void> {
    const name = imageInAddress();
    if (name !== null) {
        show(true);
        try {
            if (await openAddressed()) return;
        } catch (error) {
            const retry = (): void => {
                putImageInAddress(name);
                void followAddress();
            };
            notifyError(`Could not open ${name}`, error, { retry });
        }
    }
    switchToGridView();
    writeAddress();
}

/** The first view: the editor waits empty for the image of the address, rather than after the grid. `listed` is when the images are there. */
export function startViews(listed: Promise<void>): void {
    show(imageInAddress() !== null);
    window.addEventListener('popstate', () => void followAddress());
    if (imageInAddress() !== null) void listed.then(followAddress);
}

export function switchToGridView(): void {
    putImageInAddress(null);
    show(false);
    stopVisit();
    closeTask();
}
