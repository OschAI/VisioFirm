/** Boxes, polygons, polylines and points on the canvas. */
import type { BoxShape, PathShape, PointShape } from '../../core/annotypes/shapes.js';
import type { Point } from '../../core/types.js';
import { selection } from '../state/selection.js';
import { inHand } from '../state/tool.js';
import { ctx, toCanvasCoords, viewport } from '../state/view.js';
import { strokeCurrentPath, styleOf } from './style.js';

export function drawBox(anno: BoxShape): void {
    ctx.save();
    const style = styleOf(anno);
    const centerX = anno.x + anno.width / 2;
    const centerY = anno.y + anno.height / 2;
    const canvasCenter = toCanvasCoords(centerX, centerY);
    ctx.translate(canvasCenter.x, canvasCenter.y);
    if (anno.rotation) ctx.rotate(anno.rotation * Math.PI / 180);
    const topLeft = { x: -anno.width * viewport.zoom / 2, y: -anno.height * viewport.zoom / 2 };
    const size = { width: anno.width * viewport.zoom, height: anno.height * viewport.zoom };
    const perimeter = 2 * (size.width + size.height);
    ctx.beginPath();
    ctx.rect(topLeft.x, topLeft.y, size.width, size.height);
    ctx.globalAlpha = style.alpha;
    ctx.setLineDash(style.dash);
    if (style.renderMode === 'fill' || style.renderMode === 'outline_fill') {
        ctx.fillStyle = style.fillColor;
        ctx.fill();
    }
    if (style.renderMode === 'outline' || style.renderMode === 'outline_fill') {
        strokeCurrentPath(style, { selected: anno === selection.annotation, perimeter });
    }
    ctx.restore();
}

/** Lay the path through its points, on the canvas; how long it is. */
function tracePath(points: readonly Point[], closed: boolean): number {
    const screen = points.map(({ x, y }) => toCanvasCoords(x, y));
    let length = 0;
    ctx.beginPath();
    screen.forEach((point, index) => {
        if (!index) {
            ctx.moveTo(point.x, point.y);
            return;
        }
        length += Math.hypot(point.x - screen[index - 1].x, point.y - screen[index - 1].y);
        ctx.lineTo(point.x, point.y);
    });
    if (!closed) return length;
    ctx.closePath();
    const last = screen[screen.length - 1];
    return length + Math.hypot(screen[0].x - last.x, screen[0].y - last.y);
}

export function drawPolygon(anno: PathShape): void {
    if (!anno.points.length) return;
    ctx.save();
    const style = styleOf(anno);
    const closed = anno.closed === true;
    const perimeter = tracePath(anno.points, closed);
    ctx.globalAlpha = style.alpha;
    ctx.setLineDash(style.dash);
    if (closed && style.renderMode !== 'outline') {
        ctx.fillStyle = style.fillColor;
        ctx.fill();
    }
    if (!closed || style.renderMode !== 'fill') {
        strokeCurrentPath(style, { selected: anno === selection.annotation, perimeter });
    }
    // The points of one being drawn.
    if (!closed) {
        for (const point of anno.points) {
            const p = toCanvasCoords(point.x, point.y);
            ctx.beginPath();
            ctx.arc(p.x, p.y, 3, 0, Math.PI * 2);
            ctx.fillStyle = 'red';
            ctx.fill();
        }
    }
    ctx.restore();
}

/** An open polyline: the polygon tool's path, without closing or filling it. */
export function drawPolyline(anno: PathShape): void {
    if (!anno.points.length) return;
    ctx.save();
    const style = styleOf(anno);
    const perimeter = tracePath(anno.points, false);
    ctx.globalAlpha = style.alpha;
    ctx.setLineDash(style.dash);
    const selected = anno === selection.annotation;
    strokeCurrentPath(style, { selected, perimeter });
    if (selected || anno === inHand.draft) {
        anno.points.forEach((point, index) => {
            const p = toCanvasCoords(point.x, point.y);
            ctx.beginPath();
            ctx.arc(p.x, p.y, 3.5, 0, Math.PI * 2);
            ctx.fillStyle = selected && index === selection.point ? '#2563eb' : '#ffffff';
            ctx.fill();
            ctx.lineWidth = 1.5;
            ctx.strokeStyle = style.strokeColor;
            ctx.stroke();
        });
    }
    ctx.restore();
}

/** One point: a filled dot with a white ring, on the class's colour. */
export function drawPoint(anno: PointShape): void {
    const [at] = anno.points;
    const p = toCanvasCoords(at.x, at.y);
    const style = styleOf(anno);
    ctx.save();
    ctx.globalAlpha = style.alpha;
    ctx.setLineDash(style.dash);
    ctx.beginPath();
    ctx.arc(p.x, p.y, 5, 0, Math.PI * 2);
    ctx.fillStyle = style.strokeColor;
    ctx.fill();
    ctx.setLineDash([]);
    ctx.lineWidth = 2;
    ctx.strokeStyle = '#ffffff';
    ctx.stroke();
    if (anno === selection.annotation) {
        ctx.beginPath();
        ctx.arc(p.x, p.y, 9, 0, Math.PI * 2);
        ctx.lineWidth = 2.5;
        ctx.strokeStyle = style.strokeColor;
        ctx.stroke();
    }
    ctx.restore();
}
