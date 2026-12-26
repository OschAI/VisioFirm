/** Which shape, or which of its handles, is under the pointer. */
import { ROTATION_LIFT, isInObb, obbHandleAt } from '../core/annotypes/obbHandles.js';
import {
    isBox, isBox3D, isPath, isPlaced, isPoint, isPose, type PathShape, type PoseShape,
} from '../core/annotypes/shapes.js';
import { preferences } from '../core/preferences.js';
import type { Annotation, Point } from '../core/types.js';
import { silhouetteContains } from '../scene3d/camera.js';
import { isNear, placesInView } from './placed.js';
import { inView } from './state/image.js';
import { NO_POINT } from './state/selection.js';
import { typeOf } from './state/task.js';
import { onCanvas, toCanvasCoords, toImageCoords, viewport } from './state/view.js';
import { isAnnotationPickable } from './state/visible.js';

/** How close to a box or polygon handle a click counts, in screen pixels: at least the handle drawn. */
export function grabReach(): number {
    return Math.max(12, preferences.handle_size + 2);
}

/** The same in image pixels, never less than `least`. */
const reachOnImage = (least: number): number => Math.max(least, grabReach() / Math.max(viewport.zoom, 0.01));

const apart = (a: Point, b: Point): number => Math.hypot(a.x - b.x, a.y - b.y);

/** How far a point is from a line between two others. */
function distanceToLine(point: Point, start: Point, end: Point): number {
    const dx = end.x - start.x;
    const dy = end.y - start.y;
    const lengthSquared = dx * dx + dy * dy;
    if (lengthSquared === 0) return apart(point, start);
    const t = Math.max(0, Math.min(1, ((point.x - start.x) * dx + (point.y - start.y) * dy) / lengthSquared));
    return apart(point, { x: start.x + t * dx, y: start.y + t * dy });
}

/** The first point of the path's edge nearest to `point`; -1 for a path without an edge. */
export function nearestEdge(path: PathShape, point: Point): number {
    const { points } = path;
    const edges = points.slice(1).map((end, index) => distanceToLine(point, points[index], end));
    if (path.closed && points.length > 2) edges.push(distanceToLine(point, points[points.length - 1], points[0]));
    return edges.reduce((nearest, distance, index) => (nearest < 0 || distance < edges[nearest] ? index : nearest), -1);
}

function isInPolygon(points: readonly Point[], at: Point): boolean {
    let inside = false;
    for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
        const a = points[i];
        const b = points[j];
        if ((a.y > at.y) !== (b.y > at.y) && at.x < (b.x - a.x) * (at.y - a.y) / (b.y - a.y) + a.x) inside = !inside;
    }
    return inside;
}

function isOnLine(points: readonly Point[], at: Point): boolean {
    const reach = reachOnImage(5);
    return points.some((point, index) => apart(point, at) <= reach
        || (index > 0 && distanceToLine(at, points[index - 1], point) <= reach));
}

/** On a joint, or in the box around the pose. */
function isOnPose(pose: PoseShape, at: Point): boolean {
    const reach = reachOnImage(5);
    if (pose.keypoints.some(([x, y, v]) => v > 0 && apart({ x, y }, at) <= reach)) return true;
    return isPlaced(pose) && pose.width > 0
        && pose.x <= at.x && at.x <= pose.x + pose.width && pose.y <= at.y && at.y <= pose.y + pose.height;
}

/** Whether a shape covers a point of the image. */
function covers(annotation: Annotation, at: Point): boolean {
    if (isBox(annotation)) return isInObb(annotation, at);
    if (isBox3D(annotation)) return silhouetteContains(annotation.box3d, at.x, at.y);
    if (isPath(annotation)) {
        return annotation.type === 'polygon' ? isInPolygon(annotation.points, at) : isOnLine(annotation.points, at);
    }
    if (isPoint(annotation)) return apart(annotation.points[0], at) <= reachOnImage(6);
    return isPose(annotation) && isOnPose(annotation, at);
}

/** The index of the shape's handle or point under a point of the canvas; null for none. */
export function handleAt(annotation: Annotation, at: Point): number | null {
    if (isBox(annotation)) {
        return obbHandleAt(onCanvas(annotation), at, grabReach(), ROTATION_LIFT / viewport.zoom, typeOf(annotation).rotates);
    }
    const near = (x: number, y: number): boolean => apart(at, toCanvasCoords(x, y)) < grabReach();
    let index = -1;
    if (isPath(annotation) || isPoint(annotation)) index = annotation.points.findIndex(({ x, y }) => near(x, y));
    else if (isPose(annotation)) index = annotation.keypoints.findIndex(([x, y, v]) => v !== 0 && near(x, y));
    return index < 0 ? null : index;
}

/**
 * The topmost shape that `found` finds something in, among those no further
 * than `reach` image pixels from the point. Hidden ones and those of another
 * task are passed by.
 */
function topmost(at: Point, reach: number, found: (annotation: Annotation) => boolean): Annotation | null {
    const places = placesInView();
    for (let i = inView.annotations.length - 1; i >= 0; i--) {
        const annotation = inView.annotations[i];
        const place = places[i];
        if (place && isNear(place, at, reach) && isAnnotationPickable(annotation) && found(annotation)) return annotation;
    }
    return null;
}

/** The topmost shape a point of the canvas is on. */
export function shapeAt(at: Point): Annotation | null {
    const point = toImageCoords(at.x, at.y);
    return topmost(point, reachOnImage(6), (annotation) => covers(annotation, point));
}

export interface Picked {
    annotation: Annotation;
    /** The point or handle picked on it, `NO_POINT` for the shape itself. */
    point: number;
}

/** What a click with the select tool picks: a handle of any shape first, then the topmost shape. */
export function pickAt(at: Point): Picked | null {
    let point: number | null = null;
    // The handle that turns a box is above it.
    const reach = (grabReach() + ROTATION_LIFT / viewport.zoom) / viewport.zoom;
    const held = topmost(toImageCoords(at.x, at.y), reach, (annotation) => {
        point = handleAt(annotation, at);
        return point !== null;
    });
    if (held && point !== null) return { annotation: held, point };
    const annotation = shapeAt(at);
    return annotation && { annotation, point: annotation.type === 'point' ? 0 : NO_POINT };
}
