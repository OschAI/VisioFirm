/**
 * When an edited 3D box is saved.
 *
 * Edits only mark the image; it is saved once, when the box is finished
 * with: deselected or swapped for another, a box deleted, or the image
 * changed. Switching between Image, Depth and 3D does not save: it is the
 * same image and the same boxes, shown another way.
 *
 * Those saves are drafts. They used to go through Approve, which accepted
 * every suggestion on the image above the confidence slider -- nudge one box
 * and the image's other twenty suggestions became annotations. A draft keeps
 * untouched suggestions as suggestions, as Save does; only Approve takes them all.
 */
import { unsavedEdits } from './shared/saves.js';
import { inView } from './state/image.js';
import { isFinished, saveDraft } from './tabs.js';

/** Whether a 3D box changed since the image was last saved. */
let editedSinceSave = false;

/** Note that a 3D box changed; it is saved when the annotator moves on. */
export function markBox3DEdited(): void {
    editedSinceSave = true;
}

/** The image was saved by the person: nothing is left to save of a 3D box. */
export function box3DSaved(): void {
    editedSinceSave = false;
}

/** Save a draft now if a 3D box changed since the last save. */
export function saveBox3DEdits(): void {
    if (!editedSinceSave) return;
    editedSinceSave = false;
    // Undone since, or thrown away for the server's copy.
    if (!unsavedEdits(inView.editKey) || isFinished()) return;
    // Not lost when it fails: still in the page, and the next save or Approve sends it.
    void saveDraft().then((saved) => { if (!saved) editedSinceSave = true; });
}
