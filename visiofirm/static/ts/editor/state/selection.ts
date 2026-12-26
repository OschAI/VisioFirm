/** The object, point and class picked. */
import { shapeOf } from '../../core/annotypes/identity.js';
import type { Annotation } from '../../core/types.js';
import { isMarked } from './objectMarks.js';
import { requestDraw, requestMoving } from './redraw.js';

/** No point of the selected object picked. */
export const NO_POINT = -1;

interface Selection {
    annotation: Annotation | null;
    /** The point or handle picked on it, by index; a box's rotation handle is `ROTATION_HANDLE`. */
    point: number;
    /** The class the next object is drawn with. */
    className: string | null;
    /** The class of the image, in a task of one class per image. */
    imageClass: string | null;
    /** The object was just drawn, not picked: a class chosen now is for the next one. */
    justDrawn: boolean;
}

const state: Selection = { annotation: null, point: NO_POINT, className: null, imageClass: null, justDrawn: false };

export const selection: Readonly<Selection> = state;

const listeners: Array<(annotation: Annotation | null) => void> = [];

/**
 * Told whenever an object is selected, wherever that is done, and the same one
 * again: one place rather than a call beside each of the dozen that select.
 */
export function onSelectionChange(listener: (annotation: Annotation | null) => void): void {
    listeners.push(listener);
}

/** Select an object, or none, as for a locked one. The point picked stays with the same shape; `selectPoint`, after this, picks another. */
export function select(chosen: Annotation | null): void {
    const annotation = chosen && isMarked('locked', chosen) ? null : chosen;
    if (!annotation || !state.annotation || shapeOf(annotation) !== shapeOf(state.annotation)) state.point = NO_POINT;
    state.annotation = annotation;
    state.justDrawn = false;
    requestDraw();
    for (const listener of listeners) listener(annotation);
}

/** Select an object as it is drawn. */
export function selectDrawn(annotation: Annotation): void {
    select(annotation);
    state.justDrawn = true;
}

export function selectPoint(index: number): void {
    state.point = index;
    requestMoving();
}

export function pickClass(name: string | null): void {
    state.className = name;
    requestMoving();
}

export function setImageClass(name: string | null): void {
    state.imageClass = name;
}
