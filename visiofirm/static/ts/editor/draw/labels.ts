/** What is drawn at a shape: its class's name, its place in the reading order, and its handles when selected. */
import { ROTATION_LIFT, drawObbHandles } from '../../core/annotypes/obbHandles.js';
import { isBox, isBox3D, isMask, isPath, isPoint, isPose } from '../../core/annotypes/shapes.js';
import { drawLabelTag, widestLabel } from '../../core/annotypes/styles.js';
import { preferences } from '../../core/preferences.js';
import type { Annotation, Point } from '../../core/types.js';
import { corners, project } from '../../scene3d/camera.js';
import { sortedLines } from '../ocrRegions.js';
import { inView } from '../state/image.js';
import { selection } from '../state/selection.js';
import { typeOf } from '../state/task.js';
import { ctx, onCanvas, toCanvasCoords, viewport } from '../state/view.js';
import type { Area } from './sheets.js';
import { styleOf } from './style.js';

/** How far a tag or a badge reaches above, below or left of its corner, at most. */
const OVERHANG = 100;

/** Whether what is written at a corner may show; one that begins left of the view may still reach into it. */
const mayShow = (at: Point, area: Area): boolean =>
    at.x < area.right + OVERHANG && at.y > area.top - OVERHANG && at.y < area.bottom + OVERHANG;

/** The top-left corner of what holds the points, on the canvas; null for none. */
function topLeftOf(points: readonly Point[]): Point | null {
    if (!points.length) return null;
    const screen = points.map(({ x, y }) => toCanvasCoords(x, y));
    return { x: Math.min(...screen.map((p) => p.x)), y: Math.min(...screen.map((p) => p.y)) };
}

/** The shape's top-left corner on screen, where its label goes. */
function labelAnchor(anno: Annotation): Point | null {
    if (isBox(anno) || isMask(anno)) return toCanvasCoords(anno.x, anno.y);
    if (isPath(anno) || isPoint(anno)) return topLeftOf(anno.points);
    if (isPose(anno)) return topLeftOf(anno.keypoints.filter(([, , v]) => v > 0).map(([x, y]) => ({ x, y })));
    if (!isBox3D(anno)) return null;
    // Over the box's highest visible corner, so the label does not sit
    // inside the wireframe.
    const screen = corners(anno.box3d).map(project).filter((point): point is Point => point !== null)
        .map(({ x, y }) => toCanvasCoords(x, y));
    return screen.reduce<Point | null>((best, point) => (!best || point.y < best.y ? point : best), null);
}

export function drawLabel(anno: Annotation, area: Area): void {
    const at = labelAnchor(anno);
    if (at && mayShow(at, area) && at.x + widestLabel(anno) > area.left) drawLabelTag(ctx, anno, at.x, at.y);
}

/** The number of each text region in the reading order of its task, as in the panel. */
const order: { changes: number; numbers: Map<Annotation, number> } = { changes: -1, numbers: new Map() };

function orderNow(): Map<Annotation, number> {
    if (order.changes === inView.changes) return order.numbers;
    const regions = inView.annotations.filter((anno) => typeOf(anno).key === 'text_region');
    const numbers = new Map<Annotation, number>();
    for (const task of new Set(regions.map((region) => region.task))) {
        sortedLines(regions.filter((region) => region.task === task)).forEach((region, index) => numbers.set(region, index + 1));
    }
    Object.assign(order, { changes: inView.changes, numbers });
    return numbers;
}

/** The number of a text region in its image's reading order, on its corner. */
export function drawReadingOrder(anno: Annotation, area: Area): void {
    const number = orderNow().get(anno);
    if (number !== undefined) drawOrderBadge(anno, number, area);
}

/** The blue 1..n circle on a text region's top-left corner: its reading order. */
function drawOrderBadge(anno: Annotation, number: number, area: Area): void {
    const anchor = labelAnchor(anno);
    if (!anchor || !mayShow(anchor, area) || anchor.x + OVERHANG < area.left) return;
    const style = styleOf(anno);
    const x = anchor.x + 9;
    const y = anchor.y + 9;
    ctx.save();
    ctx.globalAlpha = Math.max(0.35, style.alpha);
    ctx.beginPath();
    ctx.arc(x, y, 9, 0, Math.PI * 2);
    ctx.fillStyle = '#2563eb';
    ctx.fill();
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = '#ffffff';
    ctx.stroke();
    ctx.fillStyle = '#ffffff';
    ctx.font = '600 11px Inter, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(String(number), x, y + 0.5);
    ctx.restore();
}

/** The dots to drag a selected box, polygon or polyline by; other shapes draw their own. */
export function drawSelectionHandles(anno: Annotation): void {
    const radius = preferences.handle_size;
    if (isBox(anno)) {
        drawObbHandles(ctx, onCanvas(anno), selection.point, radius, ROTATION_LIFT / viewport.zoom, typeOf(anno).rotates);
        return;
    }
    if (!isPath(anno)) return;
    ctx.fillStyle = 'red';
    anno.points.forEach((point, index) => {
        const p = toCanvasCoords(point.x, point.y);
        ctx.beginPath();
        ctx.arc(p.x, p.y, radius, 0, Math.PI * 2);
        ctx.fill();
        if (index !== selection.point) return;
        ctx.beginPath();
        ctx.arc(p.x, p.y, radius + 10, 0, Math.PI * 2);
        ctx.strokeStyle = 'blue';
        ctx.lineWidth = 3;
        ctx.stroke();
    });
}
