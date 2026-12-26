/** A pose on the canvas: its skeleton, and its joints as they were placed, tracked or seen. */
import type { PoseShape } from '../../core/annotypes/shapes.js';
import { isPlaced } from '../../core/annotypes/shapes.js';
import type { Skeleton } from '../../core/types.js';
import { colourOf, schemaOf } from '../state/page.js';
import { ctx, toCanvasCoords, viewport } from '../state/view.js';

/** `ghost`: the same object some frames before, small and faint. */
interface Look {
    alpha: number;
    ghost?: boolean;
}

/** The box around the joints, faintly. */
function drawFrame(pose: PoseShape, colour: string, alpha: number): void {
    if (!isPlaced(pose) || pose.width <= 0 || pose.height <= 0) return;
    const at = toCanvasCoords(pose.x, pose.y);
    ctx.save();
    ctx.setLineDash([4, 4]);
    ctx.globalAlpha = 0.45 * alpha;
    ctx.strokeStyle = colour;
    ctx.lineWidth = 1;
    ctx.strokeRect(at.x, at.y, pose.width * viewport.zoom, pose.height * viewport.zoom);
    ctx.restore();
}

function drawEdges({ keypoints }: PoseShape, { edges }: Skeleton, colour: string, { alpha, ghost }: Look): void {
    ctx.globalAlpha = alpha * (ghost ? 0.7 : 0.9);
    ctx.strokeStyle = colour;
    ctx.lineWidth = ghost ? 1 : 1.8;
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    ctx.beginPath();
    for (const [a, b] of edges) {
        const [from, to] = [keypoints[a], keypoints[b]];
        if (!from || !to || from[2] === 0 || to[2] === 0) continue;
        const [start, end] = [toCanvasCoords(from[0], from[1]), toCanvasCoords(to[0], to[1])];
        ctx.moveTo(start.x, start.y);
        ctx.lineTo(end.x, end.y);
    }
    ctx.stroke();
}

function dot(x: number, y: number, radius: number, colour: string): void {
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.fillStyle = colour;
    ctx.fill();
}

function ring(colour: string, width: number, dashed: boolean): void {
    ctx.setLineDash(dashed ? [2, 2] : []);
    ctx.lineWidth = width;
    ctx.strokeStyle = colour;
    ctx.stroke();
}

/** One joint: filled where a person placed it, hollow where it was tracked; dashed when it is hidden behind something. */
function drawJoint(x: number, y: number, occluded: boolean, tracked: boolean, colour: string): void {
    if (tracked) {
        dot(x, y, 4, 'rgba(255, 255, 255, 0.9)');
        ring(colour, 2, occluded);
    } else if (occluded) {
        dot(x, y, 4, 'rgba(255, 255, 255, 0.92)');
        ring(colour, 2, true);
        dot(x, y, 1.4, colour);
    } else {
        dot(x, y, 4, colour);
        ring('#ffffff', 1.5, false);
    }
}

export function drawPose(pose: PoseShape, look: Look): void {
    if (!pose.keypoints.length) return;
    const skeleton = schemaOf(pose.label)?.skeleton ?? null;
    const colour = colourOf(pose.label, '#2563eb');
    ctx.save();
    if (!look.ghost) drawFrame(pose, colour, look.alpha);
    if (skeleton) drawEdges(pose, skeleton, colour, look);
    pose.keypoints.forEach(([x, y, v], index) => {
        if (v === 0) return;
        const at = toCanvasCoords(x, y);
        const own = skeleton?.points[index]?.color ?? skeleton?.colors?.[index] ?? colour;
        ctx.save();
        ctx.globalAlpha = look.alpha;
        if (look.ghost) dot(at.x, at.y, 2.4, own);
        else drawJoint(at.x, at.y, v === 1, pose.isPreannotation, own);
        ctx.restore();
    });
    ctx.restore();
}
