/** The history of the image in view, and the edits every shape has: undo, redo, delete and duplicate. */
import { deleteConfirmed } from '../ui/preferenceForm.js';
import { copyShapes, sameShape } from '../core/annotypes/identity.js';
import type { Annotation } from '../core/types.js';
import { duplicateAnnotation } from './geometry.js';
import { confidenceOf, textMetaOf } from './ocrRegions.js';
import type { Turn } from './shared/conflict.js';
import { editState, enterState, noteEdit, type EditState } from './shared/saves.js';
import { annotationsChanged, inView, setAnnotations } from './state/image.js';
import { select, selection, setImageClass } from './state/selection.js';
import { itemLabel } from './taskSwitcher.js';

/** The states before the one shown, per image and tab, oldest first. */
const undoStack: Record<string, Annotation[][]> = {};
/** What undo took back, for redo; any new edit clears it. */
const redoStack: Record<string, Annotation[][]> = {};
/** Which state of the edits each snapshot is, so going back to it is known for what it is. */
const stateOf = new WeakMap<Annotation[], EditState>();
/** The snapshots beside a merge, and what else the step over it does. */
const turns = new WeakMap<Annotation[], Turn>();
const historyListeners: Array<() => void> = [];

/** Told after an undo, a redo or a jump in the history replaced the annotations. */
export function onHistoryChange(listener: () => void): void {
    historyListeners.push(listener);
}

function snapshot(key = inView.editKey, annotations = inView.annotations): Annotation[] {
    const copy = copyShapes(annotations);
    stateOf.set(copy, editState(key));
    return copy;
}

/** Leave a state behind, to come back to; there is no way forward from here then. */
function leave(key: string, state: Annotation[]): void {
    const stack = undoStack[key] ??= [];
    if (stack.length >= 50) stack.shift();
    stack.push(state);
    delete redoStack[key];
}

/**
 * Begin an edit: the annotation as it stands goes on the undo stack. False
 * when the one in view is not the person's to change (someone else's pass, a
 * comparison): the caller then changes nothing. Every edit starts here, so
 * this has the canvas drawn after it.
 */
export function pushToUndoStack(): boolean {
    if (!inView.editKey || inView.readOnly) return false;
    leave(inView.editKey, snapshot());
    noteEdit(inView.editKey);
    annotationsChanged();
    return true;
}

function restore(state: Annotation[]): void {
    setAnnotations(state);
    setImageClass(itemLabel());
    // What the person selected, if it is still there, and nothing else: a class picked next renames it.
    select(sameShape(state, selection.annotation));
    for (const listener of historyListeners) listener();
}

/** The states of the image in view, oldest first, and which one is shown. */
export function historyStates(): { states: Annotation[][]; at: number } {
    const before = undoStack[inView.editKey] ?? [];
    const after = redoStack[inView.editKey] ?? [];
    return { states: [...before, inView.annotations, ...[...after].reverse()], at: before.length };
}

/** Go `steps` forward (or back, when negative) in the history; steps past either end are not taken. */
export function travel(steps: number): void {
    const key = inView.editKey;
    const before = undoStack[key] ??= [];
    const after = redoStack[key] ??= [];
    const [from, to] = steps < 0 ? [before, after] : [after, before];
    const count = Math.min(Math.abs(steps), from.length);
    if (!count) return;
    let state = snapshot();
    for (let step = 0; step < count; step++) {
        const next = from.pop();
        if (!next) break;
        to.push(state);
        const turn = turns.get(next);
        if (turn) turns.set(state, turn());
        state = next;
    }
    const reached = stateOf.get(state);
    if (reached) enterState(key, reached);
    restore(state);
}

/** These annotations of an item, in view or not, are being merged with somebody else's: `turn` goes with the way back. */
export function leaveForMerge(key: string, annotations: Annotation[], turn: Turn): void {
    const state = snapshot(key, annotations);
    turns.set(state, turn);
    leave(key, state);
}

/** The item was read as somebody else left it: a step back would undo theirs. True when there was one to take. */
export function endHistory(key: string): boolean {
    const had = undoable(key);
    delete undoStack[key];
    delete redoStack[key];
    return had;
}

/** The editor's undo, redo, delete and duplicate, shared by the toolbar and the keyboard. */
export const undo = (): void => travel(-1);
export const redo = (): void => travel(1);
export const undoable = (key = inView.editKey): boolean => (undoStack[key]?.length ?? 0) > 0;
export const redoable = (key = inView.editKey): boolean => (redoStack[key]?.length ?? 0) > 0;

/**
 * A suggestion the person accepts or edits becomes theirs: it is no longer
 * what the model said, so it is drawn solid and saved as an annotation, while
 * those around it stay suggestions.
 */
export function adopt(annotation: Annotation | null | undefined): void {
    if (!annotation?.isPreannotation) return;
    // How sure the engine was of a text stays known.
    if (annotation.textMeta) annotation.textMeta = { ...textMetaOf(annotation), confidence: confidenceOf(annotation) };
    annotation.isPreannotation = false;
    delete annotation.confidence;
}

export async function deleteSelected(): Promise<void> {
    const target = selection.annotation;
    if (!target || !(await deleteConfirmed(target.label))) return;
    // Another image may be in view by now.
    if (!inView.annotations.includes(target) || !pushToUndoStack()) return;
    setAnnotations(inView.annotations.filter(a => a !== target));
    if (selection.annotation === target) select(null);
}

export function duplicateSelected(): void {
    if (!selection.annotation || !pushToUndoStack()) return;
    const duplicate = duplicateAnnotation(selection.annotation);
    setAnnotations([...inView.annotations, duplicate]);
    select(duplicate);
}
