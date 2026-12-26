/**
 * The single objects a person hid, or locked: as long as the page is open, through every edit and undo.
 * Neither is stored, and a hidden object is saved and approved like the others.
 */
import { shapeOf } from '../../core/annotypes/identity.js';
import type { Annotation } from '../../core/types.js';
import { requestDraw } from './redraw.js';

export type Mark = 'hidden' | 'locked';

const marked: Record<Mark, Set<symbol>> = { hidden: new Set(), locked: new Set() };

/** Whether it was hidden, or locked: a locked one cannot be selected, and so not changed. */
export const isMarked = (mark: Mark, annotation: Annotation): boolean =>
    marked[mark].size > 0 && marked[mark].has(shapeOf(annotation));

export function setMark(mark: Mark, annotation: Annotation, on: boolean): void {
    marked[mark][on ? 'add' : 'delete'](shapeOf(annotation));
    requestDraw();
}
