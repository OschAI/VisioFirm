/** Which shape, and which of its points, is under the pointer. */
import { isBox, isPath, isPlaced, isPose } from '../core/annotypes/shapes.js';
import type { Annotation, Point } from '../core/types.js';
import { toCanvasCoords } from './state/view.js';

/** How far from a point a press still takes hold of it, in canvas pixels. */
const REACH = 20;
/** How far around a pose a press still picks it, in picture pixels. */
const AROUND_POSE = 10;

/** Where the points are that a shape can be held by, in picture pixels, each with its index; the corners of a box: top left, top right, bottom left, bottom right. */
export function pointsOf(shape: Annotation): Array<Point & { index: number }> {
    if (isPose(shape)) return shape.keypoints.flatMap(([x, y, v], index) => (v > 0 ? { x, y, index } : []));
    if (isPath(shape)) return shape.points.map(({ x, y }, index) => ({ x, y, index }));
    if (!isBox(shape)) return [];
    const { x, y, width, height } = shape;
    return [[x, y], [x + width, y], [x, y + height], [x + width, y + height]].map(([px, py], index) => ({ x: px, y: py, index }));
}

export interface Held {
    shape: Annotation;
    point: number;
}

/** The point closest to a place on the canvas, of any of these shapes; null when none is near. */
export function pointAt(at: Point, shapes: readonly Annotation[]): Held | null {
    let found: Held | null = null;
    let closest = REACH;
    for (const shape of shapes) {
        for (const { x, y, index } of pointsOf(shape)) {
            const on = toCanvasCoords(x, y);
            const distance = Math.hypot(on.x - at.x, on.y - at.y);
            if (distance >= closest) continue;
            closest = distance;
            found = { shape, point: index };
        }
    }
    return found;
}

function isInside(points: readonly Point[], { x, y }: Point): boolean {
    let inside = false;
    for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
        const [a, b] = [points[i], points[j]];
        if ((a.y > y) !== (b.y > y) && x < (b.x - a.x) * (y - a.y) / (b.y - a.y) + a.x) inside = !inside;
    }
    return inside;
}

const isWithin = (shape: Annotation, { x, y }: Point, around: number): boolean => isPlaced(shape)
    && x >= shape.x - around && x <= shape.x + shape.width + around
    && y >= shape.y - around && y <= shape.y + shape.height + around;

function covers(shape: Annotation, at: Point): boolean {
    if (isBox(shape)) return isWithin(shape, at, 0);
    if (isPath(shape)) return isInside(shape.points, at);
    if (!isPose(shape)) return false;
    return shape.keypoints.some(([x, y, v]) => v > 0 && Math.hypot(x - at.x, y - at.y) <= AROUND_POSE)
        || isWithin(shape, at, AROUND_POSE);
}

/** The topmost shape under a place of the picture; null for none. */
export const shapeAt = (at: Point, shapes: readonly Annotation[]): Annotation | null =>
    [...shapes].reverse().find((shape) => covers(shape, at)) ?? null;
