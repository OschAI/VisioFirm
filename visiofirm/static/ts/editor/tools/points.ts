/** Taking a point out of the selected shape. */
import { updateKeypointsBox } from '../../core/annotypes/keypoints.js';
import { updatePolylineBox } from '../../core/annotypes/polyline.js';
import { isPath, isPose, type PathShape, type PoseShape } from '../../core/annotypes/shapes.js';
import type { Annotation, Point } from '../../core/types.js';
import { deleteSelected, pushToUndoStack, undo, undoable } from '../annotations.js';
import { handleAt } from '../picking.js';
import { select, selectPoint, selection } from '../state/selection.js';
import { inHand } from '../state/tool.js';
import { isAnnotationPickable } from '../state/visible.js';
import { drawing } from './draft.js';

/** The fewest points that still make the shape. */
const FEWEST: Record<PathShape['type'], number> = { polygon: 3, polyline: 2 };

function takeCorner(path: PathShape, index: number): boolean {
    if (!path.points[index] || path.points.length <= FEWEST[path.type] || !pushToUndoStack()) return false;
    path.points.splice(index, 1);
    if (path.type === 'polyline') updatePolylineBox(path);
    select(path);
    // The one before it is next: Delete again goes on along the outline.
    selectPoint(Math.max(0, index - 1));
    return true;
}

/** A joint keeps its place in the pose, not labelled. */
function takeJoint(pose: PoseShape, index: number): boolean {
    const isLabelled = (pose.keypoints[index]?.[2] ?? 0) > 0;
    if (!isLabelled || pose.keypoints.filter(([, , v]) => v > 0).length < 2 || !pushToUndoStack()) return false;
    pose.keypoints[index] = [0, 0, 0];
    updateKeypointsBox(pose);
    select(pose);
    return true;
}

function takePoint(shape: Annotation, index: number): boolean {
    if (isPath(shape)) return takeCorner(shape, index);
    return isPose(shape) && takeJoint(shape, index);
}

/** Delete: the last point of what is being drawn, else the point selected, else the shape: also when it has no point to spare. */
export function deletePicked(): void {
    if (drawing.takeBack()) return;
    const { annotation, point } = selection;
    if (annotation && !takePoint(annotation, point)) void deleteSelected();
}

/** Delete the point of the selected shape at a place of the canvas; false when none is there. */
export function deletePointAt(at: Point): boolean {
    const shape = selection.annotation;
    if (!shape || !(isPath(shape) || isPose(shape)) || !isAnnotationPickable(shape)) return false;
    const index = handleAt(shape, at);
    if (index === null) return false;
    selectPoint(index);
    deletePicked();
    return true;
}

/** Undo: the last point of what is being drawn, what Esc dropped, else the last edit. */
export function undoLast(): void {
    if (drawing.takeBack()) return;
    if (drawing.isDropped()) drawing.bringBack();
    else undo();
}

export const canUndoLast = (): boolean => inHand.draft !== null || drawing.isDropped() || undoable();
