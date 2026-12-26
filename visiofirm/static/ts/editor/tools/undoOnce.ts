/** One undo step for a whole drag. */
import { pushToUndoStack } from '../annotations.js';
import { isUnsent, noteEdit } from '../shared/saves.js';
import { inView, selectedChanged } from '../state/image.js';

/**
 * For an edit of the selected shape made by dragging: puts the state before it on the undo stack
 * with the first move, as a click changes nothing. False when it may not
 * change what is in view, or that is another image by now. Asked before each
 * move, it says that the shape changes with it.
 */
export function undoOnce(): () => boolean {
    const item = inView.editKey;
    let kept = false;
    return () => {
        if (item !== inView.editKey) return false;
        if (!kept) {
            kept = pushToUndoStack();
            return kept;
        }
        selectedChanged();
        // Saved meanwhile, as when one stops typing for a moment: this is not in that save.
        if (!isUnsent(item)) noteEdit(item);
        return true;
    };
}
