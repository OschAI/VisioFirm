import { requireId } from './dom.js';
import { currentImageIndex } from './globals.js';
import { showImage } from './imageBrowser.js';
import { closeTask } from './workflow.js';
import { stopVisit } from './timeTracking.js';
/** Swap the grid view and the editor; only one is ever on screen. */
function show(editor) {
    const grid = requireId('grid-view');
    const annotation = requireId('annotation-view');
    grid.classList.toggle('show', !editor);
    grid.classList.toggle('hide', editor);
    annotation.classList.toggle('show', editor);
    annotation.classList.toggle('hide', !editor);
}
/** Open the editor on an image; without one, on the image last open, or the first. */
export function switchToAnnotationView(index = Math.max(0, currentImageIndex)) {
    show(true);
    void showImage(index);
}
export function switchToGridView() {
    show(false);
    stopVisit();
    closeTask();
}
//# sourceMappingURL=viewManagement.js.map