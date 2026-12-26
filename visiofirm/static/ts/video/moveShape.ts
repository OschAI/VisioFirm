/** Dragging a shape of the shown frame, or one of its points. */
import { shiftPath, shiftPose } from '../core/annotypes/moving.js';
import { updateKeypointsBox } from '../core/annotypes/keypoints.js';
import { resizeUpright } from '../core/annotypes/obbHandles.js';
import { isBox, isPath, isPose, type BoxShape } from '../core/annotypes/shapes.js';
import type { Annotation, Point } from '../core/types.js';
import type { Gesture } from '../editor/shared/gesture.js';
import { claim, edited, pushToUndoStack } from './edits.js';
import { annotationsChanged } from './state/frames.js';
import { NO_POINT, select, selectPoint, selection } from './state/selection.js';
import { setDraft } from './state/tool.js';
import { onPicture, viewport } from './state/view.js';

/** Keep a box on the picture, as large as it is. */
function keepOnPicture(box: BoxShape): void {
    const { width, height } = viewport.picture;
    box.x = Math.max(0, Math.min(box.x, width - box.width));
    box.y = Math.max(0, Math.min(box.y, height - box.height));
}

/** Put the held point of a shape at `to`. */
function movePoint(shape: Annotation, to: Point): void {
    if (isPose(shape)) {
        const joint = shape.keypoints[selection.point];
        if (!joint) return;
        shape.keypoints[selection.point] = [to.x, to.y, joint[2]];
        updateKeypointsBox(shape);
    } else if (isPath(shape)) {
        shape.points[selection.point] = to;
    } else if (isBox(shape)) {
        const { handle, ...resized } = resizeUpright(shape, selection.point, to, viewport.picture);
        Object.assign(shape, resized);
        selectPoint(handle);
    }
}

/** Move all of a shape as far as the pointer went. */
function moveWhole(shape: Annotation, by: Point): void {
    if (isPose(shape)) {
        shiftPose(shape, by, viewport.picture);
    } else if (isPath(shape)) {
        shiftPath(shape, by, viewport.picture);
    } else if (isBox(shape)) {
        shape.x += by.x;
        shape.y += by.y;
        keepOnPicture(shape);
    }
}

/**
 * Take hold of a shape at `from`, by one of its points or, with NO_POINT, all
 * of it. Only with the first move is it an edit: a click changes nothing, a
 * tracked box is then still a proposal.
 */
export function moving(shape: Annotation, point: number, from: Point): Gesture {
    select(shape);
    selectPoint(point);
    let last = from;
    let moved = false;
    return {
        move(at) {
            const by = { x: (at.canvas.x - last.x) / viewport.zoom, y: (at.canvas.y - last.y) / viewport.zoom };
            if (!by.x && !by.y) return;
            last = at.canvas;
            if (!moved) {
                pushToUndoStack();
                claim(shape);
                moved = true;
            }
            if (point === NO_POINT) moveWhole(shape, by);
            else movePoint(shape, onPicture(at.image));
            annotationsChanged();
        },
        end() {
            if (moved) edited();
        },
    };
}

/** Move a corner of the outline being drawn. */
export const movingCorner = (outline: Annotation, corner: number): Gesture => ({
    move(at) {
        if (!isPath(outline)) return;
        outline.points[corner] = onPicture(at.image);
        setDraft(outline);
    },
});
