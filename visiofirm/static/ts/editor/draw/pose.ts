/** A pose on the canvas: skeleton edges between labelled joints, joints coloured and styled by visibility. */
import { isPlaced, type PoseShape } from '../../core/annotypes/shapes.js';
import { preferences } from '../../core/preferences.js';
import type { DrawStyle } from '../../core/annotypes/styles.js';
import type { Point, Skeleton } from '../../core/types.js';
import { selection } from '../state/selection.js';
import { schemaFor } from '../state/task.js';
import { inHand } from '../state/tool.js';
import { ctx, toCanvasCoords, viewport } from '../state/view.js';
import { styleOf } from './style.js';

/** The box around the joints, faintly. */
function drawFrame(anno: PoseShape, style: DrawStyle): void {
    if (!isPlaced(anno) || anno.width <= 0 || anno.height <= 0) return;
    const topLeft = toCanvasCoords(anno.x, anno.y);
    ctx.save();
    ctx.setLineDash([4, 4]);
    ctx.globalAlpha = style.alpha * 0.5;
    ctx.strokeStyle = style.strokeColor;
    ctx.lineWidth = 1;
    ctx.strokeRect(topLeft.x, topLeft.y, anno.width * viewport.zoom, anno.height * viewport.zoom);
    ctx.restore();
}

function drawEdges({ keypoints }: PoseShape, skeleton: Skeleton, style: DrawStyle): void {
    ctx.globalAlpha = style.alpha;
    ctx.strokeStyle = style.strokeColor;
    ctx.lineWidth = Math.max(1.2, style.strokeWidth * 0.75);
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    ctx.beginPath();
    for (const [a, b] of skeleton.edges) {
        const from = keypoints[a];
        const to = keypoints[b];
        if (!from || !to || from[2] === 0 || to[2] === 0) continue;
        const start = toCanvasCoords(from[0], from[1]);
        const end = toCanvasCoords(to[0], to[1]);
        ctx.moveTo(start.x, start.y);
        ctx.lineTo(end.x, end.y);
    }
    ctx.stroke();
}

/** A filled dot, or for an occluded joint a hollow ring with a dot at its centre. */
function drawJoint(p: Point, occluded: boolean, colour: string, alpha: number): void {
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.beginPath();
    ctx.arc(p.x, p.y, 4, 0, Math.PI * 2);
    if (occluded) {
        ctx.fillStyle = 'rgba(255, 255, 255, 0.9)';
        ctx.fill();
        ctx.setLineDash([2, 2]);
        ctx.lineWidth = 2;
        ctx.strokeStyle = colour;
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.beginPath();
        ctx.arc(p.x, p.y, 1.4, 0, Math.PI * 2);
        ctx.fillStyle = colour;
        ctx.fill();
    } else {
        ctx.fillStyle = colour;
        ctx.fill();
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = '#ffffff';
        ctx.stroke();
    }
    ctx.restore();
}

/** The ring round the joint picked, or the one just placed. */
function drawRing(p: Point, drafting: boolean): void {
    ctx.save();
    ctx.beginPath();
    ctx.arc(p.x, p.y, drafting ? 8 : preferences.handle_size + 3, 0, Math.PI * 2);
    ctx.lineWidth = 3;
    ctx.strokeStyle = drafting ? '#f59e0b' : '#2563eb';
    ctx.stroke();
    ctx.restore();
}

export function drawPose(anno: PoseShape): void {
    if (!anno.keypoints.length) return;
    const style = styleOf(anno);
    const skeleton = schemaFor(anno)?.skeleton ?? null;
    const drafting = anno === inHand.draft;
    ctx.save();
    drawFrame(anno, style);
    if (skeleton) drawEdges(anno, skeleton, style);
    anno.keypoints.forEach(([x, y, v], index) => {
        if (v === 0) return;
        const p = toCanvasCoords(x, y);
        const colour = skeleton?.points[index]?.color ?? skeleton?.colors?.[index] ?? style.strokeColor;
        drawJoint(p, v === 1, colour, style.alpha);
        if ((drafting || anno === selection.annotation) && index === selection.point) drawRing(p, drafting);
    });
    ctx.restore();
}
