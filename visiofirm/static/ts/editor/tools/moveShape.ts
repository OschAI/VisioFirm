/** The select tool: pick a shape and move it, one of its points or its handles, or turn it. */
import { updateKeypointsBox } from '../../core/annotypes/keypoints.js';
import { shiftPath, shiftPose, type Size } from '../../core/annotypes/moving.js';
import { MIN_SIDE, ROTATION_HANDLE, obbRotationTowards, resizeObb, resizeUpright } from '../../core/annotypes/obbHandles.js';
import { updatePolylineBox } from '../../core/annotypes/polyline.js';
import { isBox, isBox3D, isPath, isPoint, isPose, type BoxShape, type PathShape, type PoseShape } from '../../core/annotypes/shapes.js';
import type { Annotation, Point } from '../../core/types.js';
import { pushToUndoStack } from '../annotations.js';
import { clampBox, clampToImageBounds, movePoint } from '../geometry.js';
import { handleAt, nearestEdge, pickAt, type Picked } from '../picking.js';
import { inView } from '../state/image.js';
import { NO_POINT, select, selectPoint, selection } from '../state/selection.js';
import { work } from '../state/task.js';
import { moveView, obbOf, viewport } from '../state/view.js';
import { isAnnotationPickable } from '../state/visible.js';
import { followSelection } from '../taskSwitcher.js';
import type { Gesture, PointerAt, Press } from '../shared/gesture.js';
import { undoOnce } from './undoOnce.js';

/** How far the pointer goes, in canvas pixels, before a press is a drag. */
const DRAG_FROM = 3;
const isDrag = (from: Point, to: Point): boolean => Math.hypot(to.x - from.x, to.y - from.y) >= DRAG_FROM;

function moveBox(box: BoxShape, to: Point, by: Point, image: Size): void {
    if (selection.point < 0) {
        box.x += by.x;
        box.y += by.y;
        clampBox(box);
    } else if (work.type.rotates) {
        Object.assign(box, resizeObb(obbOf(box), selection.point, to, MIN_SIDE));
        clampBox(box);
    } else {
        const { handle, ...resized } = resizeUpright(box, selection.point, to, image);
        Object.assign(box, resized);
        selectPoint(handle);
    }
}

function movePath(path: PathShape, to: Point, by: Point, image: Size): void {
    if (path.points[selection.point]) path.points[selection.point] = to;
    else shiftPath(path, by, image);
    if (path.type === 'polyline') updatePolylineBox(path);
}

function movePose(pose: PoseShape, to: Point, by: Point, image: Size): void {
    const joint = pose.keypoints[selection.point];
    if (!joint) {
        shiftPose(pose, by, image);
        return;
    }
    pose.keypoints[selection.point] = [to.x, to.y, joint[2]];
    updateKeypointsBox(pose);
}

/** Move what is picked of a shape to `to`, or all of it `by` as much as the pointer went. */
function move(annotation: Annotation, to: Point, by: Point, image: Size): void {
    if (isBox(annotation)) moveBox(annotation, to, by, image);
    else if (isPath(annotation)) movePath(annotation, to, by, image);
    else if (isPoint(annotation)) movePoint(annotation, to);
    else if (isPose(annotation)) movePose(annotation, to, by, image);
}

function moving(start: Point): Gesture {
    const keepForUndo = undoOnce();
    let last = start;
    return {
        move(at) {
            const by = { x: (at.canvas.x - last.x) / viewport.zoom, y: (at.canvas.y - last.y) / viewport.zoom };
            // What is selected now: an undo meanwhile puts a copy in its place.
            if (!selection.annotation || !inView.picture || (!by.x && !by.y) || !keepForUndo()) return;
            move(selection.annotation, clampToImageBounds(at.image), by, inView.picture);
            last = at.canvas;
        },
    };
}

/** Turn the selected box with the pointer. */
export function turning(): Gesture {
    const keepForUndo = undoOnce();
    return {
        move(at) {
            const box = selection.annotation;
            if (!box || !isBox(box) || !keepForUndo()) return;
            box.rotation = obbRotationTowards(box, at.image);
        },
    };
}

/** Select what is picked, with its point, or nothing. */
export function selectPicked(picked: Picked | null): void {
    if (picked) followSelection(picked.annotation);
    select(picked?.annotation ?? null);
    selectPoint(picked?.point ?? NO_POINT);
}

export const pressSelect: Press = (at) => {
    const picked = pickAt(at.canvas);
    if (!picked) return panning(at.canvas, () => selectPicked(null));
    selectPicked(picked);
    if (picked.point === ROTATION_HANDLE) return turning();
    // A 3D box on its photograph is moved by its handles alone (box3dHandles.ts).
    return isBox3D(picked.annotation) ? null : moving(at.canvas);
};

/** On empty ground: a drag moves the picture, and leaves what is selected; else it was a `click`. */
export function panning(start: Point, click: () => void): Gesture {
    const from = { x: viewport.x - start.x, y: viewport.y - start.y };
    let moved = false;
    return {
        move({ canvas: at }) {
            moved ||= isDrag(start, at);
            if (moved) moveView(from.x + at.x, from.y + at.y);
        },
        end() {
            if (!moved) click();
        },
    };
}

/**
 * A handle of the selected shape under the pointer: a drag edits the shape,
 * whatever tool is in hand. `click` is what the tool does there without one:
 * an outline may begin on another's corner. Null where there is no handle.
 */
export function grabHandle(at: PointerAt, click: () => void): Gesture | null {
    const shape = selection.annotation;
    if (!shape || isBox3D(shape) || !isAnnotationPickable(shape)) return null;
    const point = handleAt(shape, at.canvas);
    if (point === null) return null;
    let held: Gesture | null = null;
    return {
        move(to) {
            if (!held) {
                if (!isDrag(at.canvas, to.canvas)) return;
                selectPoint(point);
                held = point === ROTATION_HANDLE ? turning() : moving(at.canvas);
            }
            held.move(to);
        },
        end() {
            if (!held) click();
        },
    };
}

/** Put a point into the nearest edge of the selected polygon or polyline; false when no such shape is selected. */
export function insertPoint(at: Point): boolean {
    const path = selection.annotation;
    if (!path || !isPath(path)) return false;
    if (!pushToUndoStack()) return true;
    const edge = nearestEdge(path, at);
    path.points.splice(edge < 0 ? path.points.length : edge + 1, 0, clampToImageBounds(at));
    if (path.type === 'polyline') updatePolylineBox(path);
    return true;
}
