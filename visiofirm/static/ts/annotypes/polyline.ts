/** Polylines: an open line placed and edited like a polygon. */
import type { AnnotationTypeUI } from './registry.js';
import type { Annotation } from '../types.js';

export const POLYLINE_UI: AnnotationTypeUI = {
    key: 'polyline',
    icon: 'fa-solid fa-route',
    shape: 'polyline',
    perItem: false,
    tools: ['polyline', 'select'],
    rotates: false,
    paints: false,
    models: 'detect',
    fromOutline: () => null,
};

/** Refresh an annotation's derived box after its points moved. */
export function updatePolylineBox(annotation: Annotation): void {
    const points = annotation.points;
    if (!points?.length) return;
    const xs = points.map((point) => point.x);
    const ys = points.map((point) => point.y);
    const minX = Math.min(...xs), maxX = Math.max(...xs);
    const minY = Math.min(...ys), maxY = Math.max(...ys);
    Object.assign(annotation, {
        x: minX, y: minY,
        width: Math.max(1, maxX - minX), height: Math.max(1, maxY - minY),
    });
}
