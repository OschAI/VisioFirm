/** The shapes of a frame on the canvas, their tags and the handles of the selected one. */
import { isBox, isPath, isPose, type PoseShape } from '../../core/annotypes/shapes.js';
import { drawLabelTag, getResolvedAnnotationStyle, type DrawStyle } from '../../core/annotypes/styles.js';
import { inkOn } from '../../core/colour.js';
import { preferences } from '../../core/preferences.js';
import type { Annotation, DraftAnnotation, Point } from '../../core/types.js';
import { pointsOf } from '../picking.js';
import { colourOf } from '../state/page.js';
import { selection } from '../state/selection.js';
import { inHand } from '../state/tool.js';
import { trackNumber } from '../state/tracks.js';
import { ctx, toCanvasCoords, viewport } from '../state/view.js';
import { drawPose } from './pose.js';

/** A label tag whose text names the track, in the class's colour. */
function drawTrackTag(pose: PoseShape): void {
    const placed = pose.keypoints.filter(([, , v]) => v > 0);
    if (!placed.length) return;
    const at = toCanvasCoords(Math.min(...placed.map(([x]) => x)), Math.min(...placed.map(([, y]) => y)));
    const number = trackNumber(pose);
    const text = `${pose.label}${number ? ` #${number}` : ''}${pose.track_id != null ? ' · track' : ''}`;
    const colour = colourOf(pose.label, '#2563eb');
    const size = preferences.label_font_size;
    const padding = Math.round(size * 0.35);
    ctx.save();
    ctx.setLineDash([]);
    ctx.font = `600 ${size}px Inter, system-ui, sans-serif`;
    const width = ctx.measureText(text).width + padding * 2;
    const height = size + padding * 2;
    const top = at.y - height < 0 ? at.y : at.y - height;
    ctx.fillStyle = colour;
    ctx.fillRect(at.x, top, width, height);
    ctx.fillStyle = inkOn(colour);
    ctx.textBaseline = 'middle';
    ctx.fillText(text, at.x + padding, top + height / 2);
    ctx.restore();
}

/** A line through points of the picture; where it starts on the canvas. */
function trace(points: readonly Point[]): Point {
    const [first, ...rest] = points.map(({ x, y }) => toCanvasCoords(x, y));
    ctx.beginPath();
    ctx.moveTo(first.x, first.y);
    for (const { x, y } of rest) ctx.lineTo(x, y);
    return first;
}

/** A box or an outline, filled and outlined as its class is; where its tag goes, or null for a shape of no place. */
function drawArea(shape: Annotation, style: DrawStyle): Point | null {
    const filled = style.renderMode !== 'outline';
    const outlined = style.renderMode !== 'fill';
    ctx.globalAlpha = style.alpha;
    ctx.fillStyle = style.fillColor;
    ctx.strokeStyle = style.strokeColor;
    ctx.lineWidth = style.strokeWidth;
    ctx.setLineDash(style.dash);
    if (isBox(shape)) {
        const corner = toCanvasCoords(shape.x, shape.y);
        const [width, height] = [shape.width * viewport.zoom, shape.height * viewport.zoom];
        if (filled) ctx.fillRect(corner.x, corner.y, width, height);
        if (outlined) ctx.strokeRect(corner.x, corner.y, width, height);
        return corner;
    }
    if (!isPath(shape) || !shape.points.length) return null;
    const corner = trace(shape.points);
    ctx.closePath();
    if (filled) ctx.fill();
    if (outlined) ctx.stroke();
    return corner;
}

/**
 * One shape, in the project's layout with the person's display preferences on
 * top; tracked and interpolated ones are proposals, so they are hollow or dashed.
 */
export function drawShape(shape: Annotation): void {
    const selected = selection.annotation;
    const style = getResolvedAnnotationStyle(shape, {
        selected: shape === selected,
        dimmed: preferences.dim_unselected && selected !== null && shape !== selected,
    });
    if (isPose(shape)) {
        drawPose(shape, { alpha: style.alpha });
        if (preferences.show_labels) drawTrackTag(shape);
        return;
    }
    ctx.save();
    const corner = drawArea(shape, style);
    ctx.restore();
    if (corner && preferences.show_labels) drawLabelTag(ctx, shape, corner.x, corner.y);
}

/** Under a shape that is not stored: refused, or waiting for one that is. The panel says why. */
export function drawNotSaved(shape: Annotation, waits: boolean): void {
    const text = waits ? 'Waits' : 'Not saved';
    const points = pointsOf(shape).map(({ x, y }) => toCanvasCoords(x, y));
    if (!points.length) return;
    const [left, bottom] = [Math.min(...points.map(({ x }) => x)), Math.max(...points.map(({ y }) => y))];
    ctx.save();
    ctx.font = '600 11px Inter, system-ui, sans-serif';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = waits ? '#475569' : '#b91c1c';
    ctx.fillRect(left, bottom + 2, ctx.measureText(text).width + 10, 18);
    ctx.fillStyle = '#ffffff';
    ctx.fillText(text, left + 5, bottom + 11);
    ctx.restore();
}

/** The points a shape can be held by; the one last held is larger, except of a box. */
export function drawHandles(shape: Annotation): void {
    ctx.fillStyle = '#fff';
    ctx.strokeStyle = '#2563eb';
    ctx.lineWidth = 1.5;
    for (const { x, y, index } of pointsOf(shape)) {
        const at = toCanvasCoords(x, y);
        const held = index === selection.point && !isBox(shape);
        ctx.beginPath();
        ctx.arc(at.x, at.y, preferences.handle_size + (held ? 2 : 0), 0, 2 * Math.PI);
        ctx.fill();
        ctx.stroke();
    }
}

/** The shape being drawn. */
export function drawDraft(draft: DraftAnnotation): void {
    if (isPose(draft)) {
        drawPose(draft, { alpha: 1 });
        drawHandles(draft);
    } else if (isPath(draft) && draft.points.length) {
        const colour = colourOf(draft.label, '#cccccc');
        ctx.strokeStyle = colour;
        ctx.lineWidth = 2;
        trace(inHand.pointer ? [...draft.points, inHand.pointer] : draft.points);
        ctx.stroke();
        drawHandles(draft);
    } else if (isBox(draft)) {
        drawShape(draft);
    }
}
