/**
 * What a model suggested, decided one at a time: Accept, Reject and the next
 * one, by the buttons over the picture and by their keys. Each is an edit like
 * any other, taken back by one undo and stored by the next save.
 */
import { requireId } from '../core/dom.js';
import type { Annotation } from '../core/types.js';
import { adopt, onHistoryChange, pushToUndoStack } from './annotations.js';
import { updateClassTags } from './classBar.js';
import { updateAnnotationSummary } from './predictionFilter.js';
import { inView, setAnnotations } from './state/image.js';
import { onRedraw } from './state/redraw.js';
import { pickClass, select, selection, setImageClass } from './state/selection.js';
import { ownTask, work } from './state/task.js';
import { isAnnotationPickable } from './state/visible.js';
import { itemLabel } from './taskSwitcher.js';

/** The suggestions of the task in hand that show and are not locked. */
const waiting = (): Annotation[] => inView.annotations.filter((a) => a.isPreannotation && ownTask(a) && isAnnotationPickable(a));

/** The suggestion to decide on, one that shows: the selected one; of a label map, that of the class in hand; of an image's class, its own. */
export function chosenSuggestion(): Annotation | null {
    if (work.type.paints) return waiting().find(({ label }) => label === selection.className) ?? null;
    if (work.type.perItem) return waiting().find(({ label }) => label === selection.imageClass) ?? null;
    return waiting().find((a) => a === selection.annotation) ?? null;
}

/** Where the last one rejected was among the annotations of its image: `nextSuggestion` goes on from there. */
let rejected = { of: '', at: -1 };

export function acceptSuggestion(): void {
    const chosen = chosenSuggestion();
    if (!chosen || !pushToUndoStack()) return;
    adopt(chosen);
    // Behind what the person painted: where two masks meet, the earlier one keeps the pixels.
    setAnnotations(work.type.paints ? [...inView.annotations.filter((a) => a !== chosen), chosen] : [...inView.annotations]);
    if (!work.type.paints && !work.type.perItem) select(chosen);
    updateAnnotationSummary();
}

export function rejectSuggestion(): void {
    const chosen = chosenSuggestion();
    if (!chosen || !pushToUndoStack()) return;
    rejected = { of: inView.editKey, at: inView.annotations.indexOf(chosen) - 1 };
    setAnnotations(inView.annotations.filter((a) => a !== chosen));
    if (work.type.perItem) {
        setImageClass(itemLabel());
        updateClassTags();
    } else if (!work.type.paints) {
        select(null);
    }
    updateAnnotationSummary();
}

/** Select the suggestion after the selected one, or after the last one decided; from the last, the first. */
export function nextSuggestion(): void {
    const last = rejected.of === inView.editKey ? rejected.at : -1;
    const from = selection.annotation ? inView.annotations.indexOf(selection.annotation) : last;
    const all = waiting();
    if (work.type.paints) {
        const now = all.findIndex(({ label }) => label === selection.className);
        pickClass(all[(now + 1) % all.length].label);
        updateClassTags();
        return;
    }
    select(all.find((a) => inView.annotations.indexOf(a) > from) ?? all[0]);
}

const hasSuggestions = (): boolean => waiting().length > 0;

/** Whether there is another one to go to: an image has one class. */
export const canGoToSuggestion = (): boolean => !work.type.perItem && hasSuggestions();

/** The buttons are there while the picture has something to decide, and work once it is chosen. */
function refreshButtons(): void {
    requireId('suggestion-actions').hidden = inView.readOnly || !hasSuggestions();
    const none = chosenSuggestion() === null;
    for (const id of ['accept-suggestion', 'reject-suggestion']) requireId<HTMLButtonElement>(id).disabled = none;
}

export function initSuggestions(): void {
    requireId('accept-suggestion').addEventListener('click', acceptSuggestion);
    requireId('reject-suggestion').addEventListener('click', rejectSuggestion);
    onRedraw(refreshButtons);
    onHistoryChange(updateAnnotationSummary);
}
