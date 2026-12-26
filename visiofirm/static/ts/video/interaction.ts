/** The pointer on the canvas: what a press takes hold of or begins, panning and zooming. */
import { blockContextMenu } from '../core/dom.js';
import type { Gesture, PointerAt } from '../editor/shared/gesture.js';
import { enablePan } from '../editor/shared/panning.js';
import { closesOutline, commitPolygon, draftOutline, pressPolygon, pressRect } from './drawShape.js';
import { pressKeypoints } from './keypoints.js';
import { goOn, hold, isHolding, release } from './letGo.js';
import { moving, movingCorner } from './moveShape.js';
import { pointAt, shapeAt } from './picking.js';
import { pause } from './player.js';
import { inView } from './state/frames.js';
import { writable } from './state/page.js';
import { NO_POINT, select } from './state/selection.js';
import { inHand, pointAt as pointDraftAt } from './state/tool.js';
import { canvas, onPicture, showAt, stage, toImageCoords, viewport, zoomBy } from './state/view.js';
import { canEdit } from './waiting.js';

function pointerAt(event: MouseEvent): PointerAt {
    const { left, top } = canvas.getBoundingClientRect();
    const at = { x: event.clientX - left, y: event.clientY - top };
    return { canvas: at, image: toImageCoords(at.x, at.y), alt: event.altKey, ctrl: event.ctrlKey || event.metaKey };
}

/** What a press does: a shape there comes first, whichever tool is in hand. */
function press(at: PointerAt): Gesture | null {
    const { tool } = inHand;
    if (tool === 'polygon' && closesOutline(at.canvas)) {
        commitPolygon();
        return null;
    }
    if (tool === 'keypoints') {
        pressKeypoints(at.image);
        return null;
    }
    const outline = draftOutline();
    const held = pointAt(at.canvas, outline ? [...inView.annotations, outline] : inView.annotations);
    if (held) return held.shape === outline ? movingCorner(held.shape, held.point) : moving(held.shape, held.point, at.canvas);
    const shape = shapeAt(onPicture(at.image), inView.annotations);
    if (shape) return moving(shape, NO_POINT, at.canvas);
    if (tool === 'rect') return pressRect(at);
    if (tool === 'polygon') return pressPolygon(at);
    select(null);
    return null;
}

/** What a press does for who may only look: it selects. */
function look(at: PointerAt): void {
    select(pointAt(at.canvas, inView.annotations)?.shape ?? shapeAt(onPicture(at.image), inView.annotations));
}

function handleMouseDown(event: MouseEvent): void {
    // Drawing on the frame stops playback; Shift and drag pans it (see editor/shared/panning.ts).
    pause();
    if (event.button !== 0 || !canEdit()) return;
    release();
    if (writable) hold(press(pointerAt(event)));
    else look(pointerAt(event));
}

function handleMouseMove(event: MouseEvent): void {
    const at = pointerAt(event);
    if (isHolding()) goOn(at);
    else if (draftOutline()) pointDraftAt(onPicture(at.image));
}

export function initInteraction(): void {
    enablePan(canvas, viewport, (x, y) => showAt({ x, y }));
    canvas.addEventListener('mousedown', handleMouseDown);
    canvas.addEventListener('mousemove', handleMouseMove);
    // What is held is held over the tools and notes on the canvas, and beside it, too.
    window.addEventListener('mousemove', (event) => {
        if (isHolding() && event.target !== canvas) handleMouseMove(event);
    });
    window.addEventListener('mouseup', release);
    canvas.addEventListener('wheel', (event) => {
        event.preventDefault();
        zoomBy(event.deltaY < 0 ? 1.1 : 0.9, pointerAt(event).canvas);
    }, { passive: false });
    blockContextMenu(stage);
}
