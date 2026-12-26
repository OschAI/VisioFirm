/** Where an object is on its image, whatever it is made of. */
import { corners, project } from '../../scene3d/camera.js';
import type { Annotation, Point } from '../../core/types.js';

export interface Bounds {
    x: number;
    y: number;
    width: number;
    height: number;
}

function outline(annotation: Annotation): Point[] {
    if (annotation.box3d) return corners(annotation.box3d).map(project).filter((point): point is Point => point !== null);
    if (annotation.keypoints) return annotation.keypoints.filter(([, , v]) => v > 0).map(([x, y]) => ({ x, y }));
    if (annotation.points?.length) return annotation.points;
    const { x, y, width, height } = annotation;
    if (x === undefined || y === undefined || width === undefined || height === undefined) return [];
    const angle = (annotation.rotation || 0) * Math.PI / 180;
    const [cx, cy] = [x + width / 2, y + height / 2];
    return [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([sx, sy]) => {
        const [dx, dy] = [sx * width / 2, sy * height / 2];
        return { x: cx + dx * Math.cos(angle) - dy * Math.sin(angle), y: cy + dx * Math.sin(angle) + dy * Math.cos(angle) };
    });
}

/** The upright rectangle around an object, in image pixels; null for one with no place on it. */
export function boundsOf(annotation: Annotation): Bounds | null {
    const points = outline(annotation);
    if (!points.length) return null;
    let [left, top, right, bottom] = [Infinity, Infinity, -Infinity, -Infinity];
    for (const { x, y } of points) {
        left = Math.min(left, x);
        top = Math.min(top, y);
        right = Math.max(right, x);
        bottom = Math.max(bottom, y);
    }
    return { x: left, y: top, width: right - left, height: bottom - top };
}

interface View {
    width: number;
    height: number;
    minZoom: number;
    maxZoom: number;
}

/** The object, with what is around it, takes this share of the view. */
const SHARE = 0.4;

/** The zoom and offset that centre an object in a view, never further out than `fit`. */
export function frameObject(bounds: Bounds, view: View, fit: number): { zoom: number; x: number; y: number } {
    // A point has no size: it is shown at four times the whole image.
    const wanted = Math.min(SHARE * view.width / bounds.width, SHARE * view.height / bounds.height);
    const zoom = Math.max(view.minZoom, Math.min(view.maxZoom, Math.max(fit, Number.isFinite(wanted) ? wanted : fit * 4)));
    return {
        zoom,
        x: view.width / 2 - (bounds.x + bounds.width / 2) * zoom,
        y: view.height / 2 - (bounds.y + bounds.height / 2) * zoom,
    };
}
