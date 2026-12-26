/** Dragging the handles of the selected 3D box on the photograph. */
import { isBox3D, type Box3DShape } from '../../core/annotypes/shapes.js';
import type { Box3D, Point } from '../../core/types.js';
import { axisDirection, handles, project, withField, type Handle } from '../../scene3d/camera.js';
import { adopt } from '../annotations.js';
import { markBox3DEdited } from '../box3dSaves.js';
import { inView } from '../state/image.js';
import { select, selection } from '../state/selection.js';
import { viewport } from '../state/view.js';
import type { Gesture } from '../shared/gesture.js';
import { undoOnce } from './undoOnce.js';

/** How close to a handle a click counts, in image pixels. */
const HANDLE_GRAB = 9;

/** The handle under an image-space point, if any. */
function handleAt(box: Box3D, point: Point): Handle | null {
    const reach = HANDLE_GRAB / Math.max(viewport.zoom, 0.01);
    return handles(box).find(({ at }) => Math.hypot(at.x - point.x, at.y - point.y) <= reach) ?? null;
}

/**
 * `box` with a handle dragged from `start` to `point`.
 *
 * A face handle moves along its own axis: the pointer's travel is projected
 * onto the direction a metre of that axis takes on screen, which is what
 * makes the face keep up with the cursor at any distance or zoom. Moving a
 * face by `m` grows the extent by `m` and shifts the centre by half of it,
 * so the opposite face stays put -- push the top down and the bottom does
 * not rise to meet it.
 */
function dragged(box: Box3D, handle: Handle, start: Point, point: Point): Box3D {
    if (handle.axis === 'yaw') {
        const pivot = project([box.cx, box.cy, box.cz]);
        if (!pivot) return box;
        const angleOf = (p: Point): number => Math.atan2(p.y - pivot.y, p.x - pivot.x);
        return { ...box, yaw: box.yaw + (angleOf(point) - angleOf(start)) };
    }
    const travel = { x: point.x - start.x, y: point.y - start.y };
    const scale = Math.hypot(handle.perMetre.x, handle.perMetre.y);
    if (scale < 1e-6) return box;
    const metres = (travel.x * handle.perMetre.x + travel.y * handle.perMetre.y) / (scale * scale);
    const extent = Math.max(0.05, box[handle.axis] + metres);
    const shift = (extent - box[handle.axis]) / 2 * handle.side;
    const unit = axisDirection(box, handle.axis);
    return {
        ...withField(box, handle.axis, extent),
        cx: box.cx + unit[0] * shift,
        cy: box.cy + unit[1] * shift,
        cz: Math.max(0.05, box.cz + unit[2] * shift),
    };
}

/** Every move is applied to the box as it was when the pointer went down, not compounded. */
function dragging(annotation: Box3DShape, handle: Handle, start: Point): Gesture {
    const box = { ...annotation.box3d };
    const keepForUndo = undoOnce();
    let moved = false;
    return {
        move(at) {
            // Undone, or read again from the server, while the handle was held.
            if (!inView.annotations.includes(annotation)) return;
            // The first move is when a press on a handle becomes an edit.
            if (!moved && at.image.x === start.x && at.image.y === start.y) return;
            if (!keepForUndo()) return;
            if (!moved) adopt(annotation);
            moved = true;
            annotation.box3d = dragged(box, handle, start, at.image);
            // Re-announce the selection so the panel's numbers follow the drag.
            select(annotation);
        },
        end() {
            // A press and release with no movement in between changed nothing.
            // Kept selected, so not saved yet: it is when the annotator moves on.
            if (moved && inView.annotations.includes(annotation)) markBox3DEdited();
        },
    };
}

/** Take hold of a handle of the selected 3D box; null when none is there. */
export function grabBox3D(at: Point): Gesture | null {
    const box = selection.annotation;
    const handle = box && isBox3D(box) ? handleAt(box.box3d, at) : null;
    if (!box || !isBox3D(box) || !handle) return null;
    return dragging(box, handle, at);
}
