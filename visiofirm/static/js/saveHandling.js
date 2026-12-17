import { annotations, currentEditKey, currentImageKey, filenameOf, passesPredictionSelection, readOnly, selectedAnnotation, setSelectedAnnotation, } from './globals.js';
import { updateAnnotationSummary } from './predictionFilter.js';
import { setImageStatus } from './imageBrowser.js';
import { plural, requireId } from './dom.js';
import { saveFinal, submitter } from './annotationTabs.js';
import { noteEdit, trackSave, unsavedEdits } from './editorSaves.js';
import { reloadCurrentImage } from './imageHandling.js';
import { approved } from './workflow.js';
import { blockApproveForMissingRequired } from './objectPanel.js';
import { blockApproveForFieldIssues, saveImageFieldsForApprove } from './fieldPanel.js';
/** Approve (or, in your own pass, Submit): the image's annotations as they stand, through the save chip. */
export function initSaveHandling() {
    requireId('approve-btn').addEventListener('click', async (event) => {
        event.preventDefault();
        if (!currentImageKey || readOnly)
            return;
        const key = currentEditKey;
        const filename = filenameOf(currentImageKey);
        // Approving accepts the predictions the filter selects and drops the
        // rest. Reveal-on-demand hides them from the canvas only; it never
        // silently drops them on approve.
        const accepted = () => annotations.filter(passesPredictionSelection);
        // A required attribute left empty blocks Approve, with the field in view.
        if (blockApproveForMissingRequired(accepted()))
            return;
        // Item fields and their required/count rules block Approve too.
        if (await blockApproveForFieldIssues())
            return;
        // Another image was opened meanwhile: that one was not approved.
        if (currentEditKey !== key)
            return;
        if (annotations.some((anno) => anno.isPreannotation))
            noteEdit(key);
        // The same objects, not copies: one selected, or whose text is being read, is still on the image.
        const kept = accepted();
        for (const anno of kept)
            anno.isPreannotation = false;
        // As approved: what is edited before they are sent is the next save's.
        const sent = structuredClone(kept);
        annotations.length = 0;
        annotations.push(...kept);
        // A proposal the filter left out is gone, and no longer in hand.
        if (selectedAnnotation && !kept.includes(selectedAnnotation))
            setSelectedAnnotation(null);
        updateAnnotationSummary();
        // In your own pass, the button submits it; the final annotation is left alone.
        const submit = submitter(filename, sent);
        void trackSave(key, `Approved, ${plural(kept.length, 'object')}`, false, async () => {
            // The item's field values are saved with the annotation, or were when the image was left.
            if (currentEditKey === key && !(await saveImageFieldsForApprove()))
                throw new Error('The fields could not be saved');
            if (submit) {
                await submit();
                return;
            }
            // api.js converts each annotation to the wire shape.
            await saveFinal(filename, sent);
            setImageStatus(filename, true, false);
        }).then((saved) => {
            // In a queue, on to the next task.
            if (!saved)
                return;
            // Submitting may show what blind mode kept from you.
            if (submit && currentEditKey === key && !unsavedEdits(key))
                void reloadCurrentImage();
            approved();
        });
    });
}
//# sourceMappingURL=saveHandling.js.map