/** The image in view, as the tab in view shows it, and its annotations. */
import type { Annotation } from '../../core/types.js';
import { requestDraw, requestMoving } from './redraw.js';

interface ImageInView {
    /** Its URL; null before the first one. */
    url: string | null;
    /** The image as the tab in view edits it: what its unsaved edits, its undo steps and its saves go by. */
    editKey: string;
    /** What the canvas shows of it: its photograph or its depth; a 3D scene has none. */
    picture: HTMLImageElement | null;
    annotations: Annotation[];
    /** Counts the changes of the annotations: what is worked out from them holds until the next. */
    changes: number;
    /** The tab in view is someone else's annotation: it can be looked at, not changed. */
    readOnly: boolean;
}

const state: ImageInView = { url: null, editKey: '', picture: null, annotations: [], changes: 0, readOnly: false };

export const inView: Readonly<ImageInView> = state;

/** Another image, or the same one again; its annotations follow with `setAnnotations`. */
export function putInView(url: string, editKey: string): void {
    state.url = url;
    state.editKey = editKey;
}

export function setPicture(picture: HTMLImageElement): void {
    state.picture = picture;
    requestDraw();
}

export function setReadOnly(readOnly: boolean): void {
    state.readOnly = readOnly;
}

const listeners: Array<() => void> = [];

/** Told after the annotations are replaced (load, undo, delete, duplicate...). */
export function onAnnotationsChange(listener: () => void): void {
    listeners.push(listener);
}

/** The selected annotation changes in place, once more in the same edit: a move of a drag. */
export function selectedChanged(): void {
    state.changes++;
    requestMoving();
}

/**
 * Annotations of the list change in place, now or before the page does anything
 * else. Beginning an edit and each move of a drag say so (`pushToUndoStack`,
 * `undoOnce`); only a change that is neither has to.
 */
export function annotationsChanged(): void {
    state.changes++;
    requestDraw();
}

/** Put another list of annotations in place of the one there. */
export function setAnnotations(annotations: Annotation[]): void {
    state.annotations = annotations;
    annotationsChanged();
    for (const listener of listeners) listener();
}

/** Add to the list there: a finished drawing. What lists the objects hears of it with the next redraw. */
export function addAnnotations(...added: Annotation[]): void {
    state.annotations.push(...added);
    annotationsChanged();
}

/** Leave only these in the list there, which stays the same list: it was approved, not edited. */
export function keepAnnotations(kept: Annotation[]): void {
    state.annotations.splice(0, state.annotations.length, ...kept);
    annotationsChanged();
}
