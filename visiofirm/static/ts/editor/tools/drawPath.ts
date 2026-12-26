/** The polygon, polyline and point tools: each click is a point of the shape. */
import { updatePolylineBox } from '../../core/annotypes/polyline.js';
import { isPath, type PathShape } from '../../core/annotypes/shapes.js';
import type { Annotation, Point } from '../../core/types.js';
import { clampToImageBounds } from '../geometry.js';
import { work } from '../state/task.js';
import { inHand, setDraft } from '../state/tool.js';
import { toCanvasCoords } from '../state/view.js';
import { addDrawn, labelToDraw } from './drawBox.js';
import type { Press } from '../shared/gesture.js';
import { paintPolygon } from './mask.js';

/** How close to its first point a click ends the shape, in canvas pixels. */
const CLOSES_WITHIN = 10;

function draftPath(): PathShape | null {
    return inHand.draft && isPath(inHand.draft) ? inHand.draft : null;
}

function begin(type: PathShape['type'], at: Point): void {
    setDraft({
        type, points: [clampToImageBounds(at)], closed: false,
        label: labelToDraw(), rotation: 0, isPreannotation: false,
    });
}

function addPoint(path: PathShape, at: Point): void {
    path.points.push(clampToImageBounds(at));
    setDraft(path);
}

/** The first point of the shape being drawn, on the canvas, from `at`. */
function fromFirst(path: PathShape, at: Point): Point {
    const first = toCanvasCoords(path.points[0].x, path.points[0].y);
    return { x: Math.abs(at.x - first.x), y: Math.abs(at.y - first.y) };
}

export const pressPolygon: Press = (at) => {
    const path = draftPath();
    if (!path) begin('polygon', at.image);
    else {
        const { x, y } = fromFirst(path, at.canvas);
        if (x < CLOSES_WITHIN && y < CLOSES_WITHIN) commitPolygon();
        else addPoint(path, at.image);
    }
    return null;
};

export const pressPolyline: Press = (at) => {
    const path = draftPath();
    if (!path) begin('polyline', at.image);
    else {
        const { x, y } = fromFirst(path, at.canvas);
        if (path.points.length >= 2 && Math.hypot(x, y) < CLOSES_WITHIN) commitPolyline();
        else addPoint(path, at.image);
    }
    return null;
};

export const pressPoint: Press = (at) => {
    const place = clampToImageBounds(at.image);
    const point: Annotation = {
        type: 'point', label: labelToDraw(), rotation: 0, isPreannotation: false, ...place, points: [place],
    };
    addDrawn(point);
    return null;
};

/**
 * Finish the polygon being drawn: on a semantic project its outline is painted
 * into the label map, elsewhere it becomes an annotation, selected. With fewer
 * than three points it goes on.
 */
export function commitPolygon(): void {
    const drawn = draftPath();
    if (!drawn || drawn.points.length < 3) return;
    setDraft(null);
    if (work.type.paints) {
        paintPolygon(drawn.points);
        return;
    }
    drawn.closed = true;
    addDrawn(drawn);
}

/** Finish the polyline being drawn: two or more points become an annotation, selected; one goes on. */
export function commitPolyline(): void {
    const drawn = draftPath();
    if (!drawn || drawn.points.length < 2) return;
    setDraft(null);
    updatePolylineBox(drawn);
    addDrawn(drawn);
}
