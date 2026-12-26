/** What is selected: a shape of the shown frame and a point of it, and the class to draw. */
import type { Annotation } from '../../core/types.js';
import { requestDraw } from './redraw.js';

interface Selection {
    annotation: Annotation | null;
    /** The point or handle last held of it; NO_POINT for none. */
    point: number;
    /** The class a new shape gets; null in a project without classes. */
    className: string | null;
    /** It was just drawn, not picked: its track comes with the save of its frame. */
    justDrawn: boolean;
}

export const NO_POINT = -1;

const state: Selection = { annotation: null, point: NO_POINT, className: null, justDrawn: false };
const listeners: Array<(annotation: Annotation | null) => void> = [];

export const selection: Readonly<Selection> = state;

/** Hear of the selected object changing, as the side panel does. */
export function onSelection(listener: (annotation: Annotation | null) => void): void {
    listeners.push(listener);
}

function take(annotation: Annotation | null, justDrawn: boolean): void {
    Object.assign(state, { annotation, justDrawn });
    requestDraw();
    for (const listener of listeners) listener(annotation);
}

export const select = (annotation: Annotation | null): void => take(annotation, false);

/** Select an object as it is drawn. */
export const selectDrawn = (annotation: Annotation): void => take(annotation, true);

export function selectPoint(index: number): void {
    state.point = index;
    requestDraw();
}

export function pickClass(name: string | null): void {
    state.className = name;
}
