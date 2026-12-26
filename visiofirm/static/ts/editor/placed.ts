/**
 * The upright rectangle each shape of the image in view lies in, so that
 * finding the one under the pointer and leaving out those outside the view
 * look at a shape's whole geometry only where it can matter.
 */
import { isPlaced, isPose } from '../core/annotypes/shapes.js';
import type { Annotation, Point } from '../core/types.js';
import { boundsOf, type Bounds } from './shared/bounds.js';
import { inView } from './state/image.js';

const kept: { changes: number; places: Array<Bounds | null> } = { changes: -1, places: [] };

/** Where the shape is; null for one that is nowhere on the image. */
function placeOf(annotation: Annotation): Bounds | null {
    const place = boundsOf(annotation);
    if (!isPose(annotation) || !isPlaced(annotation)) return place;
    // The box stored with a pose is drawn, and picks it, whatever its joints say.
    const { x, y, width, height } = annotation;
    if (!place) return { x, y, width, height };
    const [left, top] = [Math.min(x, place.x), Math.min(y, place.y)];
    return {
        x: left, y: top,
        width: Math.max(x + width, place.x + place.width) - left, height: Math.max(y + height, place.y + place.height) - top,
    };
}

/** Where each of `inView.annotations` is, in image pixels, by its index; worked out again once they change. */
export function placesInView(): ReadonlyArray<Bounds | null> {
    if (kept.changes !== inView.changes) {
        kept.changes = inView.changes;
        kept.places = inView.annotations.map(placeOf);
    }
    return kept.places;
}

/** Whether a point is in the rectangle, or no further from it than `reach`. */
export const isNear = (place: Bounds, at: Point, reach: number): boolean =>
    at.x >= place.x - reach && at.x <= place.x + place.width + reach
    && at.y >= place.y - reach && at.y <= place.y + place.height + reach;
