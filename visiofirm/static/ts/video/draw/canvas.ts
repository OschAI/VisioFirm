/** All of what the canvas shows: the picture, and the annotations of the frame it is of. */
import { isPose, type PoseShape } from '../../core/annotypes/shapes.js';
import { picture, picturedIndex } from '../picture.js';
import { annotationsOn, inView } from '../state/frames.js';
import { isWaiting, refusalOf } from '../state/refused.js';
import { selection } from '../state/selection.js';
import { inHand } from '../state/tool.js';
import { clearCanvas, ctx, grid, toCanvasCoords, viewport } from '../state/view.js';
import { drawPose } from './pose.js';
import { drawDraft, drawHandles, drawNotSaved, drawShape } from './shapes.js';

/** How many frames back the selected pose is drawn as a trail. */
const TRAIL = 6;

function drawGrid(): void {
    const { picture: { width, height }, zoom } = viewport;
    const step = Math.max(10, Math.round(40 / zoom));
    const from = toCanvasCoords(0, 0);
    const to = toCanvasCoords(width, height);
    ctx.strokeStyle = 'rgba(15, 23, 42, .15)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let x = step; x < width; x += step) {
        ctx.moveTo(from.x + x * zoom, from.y);
        ctx.lineTo(from.x + x * zoom, to.y);
    }
    for (let y = step; y < height; y += step) {
        ctx.moveTo(from.x, from.y + y * zoom);
        ctx.lineTo(to.x, from.y + y * zoom);
    }
    ctx.stroke();
}

/** The selected pose on the frames before, the earliest first: `back` says how many before. */
export function trail(): Array<{ back: number; pose: PoseShape }> {
    const { annotation: selected } = selection;
    if (!selected || !isPose(selected)) return [];
    return Array.from({ length: Math.min(TRAIL, inView.index) }, (_, place) => place + 1).reverse().flatMap((back) => {
        const pose = annotationsOn(inView.index - back).filter(isPose).find((other) => (selected.track_id != null
            ? other.track_id === selected.track_id : other.label === selected.label));
        return pose ? [{ back, pose }] : [];
    });
}

export function drawCanvas(): void {
    clearCanvas();
    const { picture: { width, height }, zoom } = viewport;
    if (!width) return;
    const at = toCanvasCoords(0, 0);
    ctx.drawImage(picture, at.x, at.y, width * zoom, height * zoom);
    if (grid.shown) drawGrid();
    // Those of the frame seen: the one gone to may still be decoding.
    if (picturedIndex() !== inView.index) {
        annotationsOn(picturedIndex()).forEach(drawShape);
        return;
    }
    // Fainter the longer ago.
    for (const { back, pose } of trail()) drawPose(pose, { alpha: 0.24 * (1 - back / 8), ghost: true });
    inView.annotations.forEach(drawShape);
    for (const shape of inView.annotations) {
        if (refusalOf(shape) !== null) drawNotSaved(shape, false);
        else if (isWaiting(shape)) drawNotSaved(shape, true);
    }
    if (inHand.draft) drawDraft(inHand.draft);
    if (selection.annotation) drawHandles(selection.annotation);
}
