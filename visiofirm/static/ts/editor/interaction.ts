/**
 * The pointer on the canvas: each press, move and release goes to the tool in
 * hand. What each tool does with them is in tools/; this is the order in which
 * they are asked, and what every tool has: hovering, panning and zooming.
 */
import { ROTATION_LIFT, obbCursor, obbHandleAt } from '../core/annotypes/obbHandles.js';
import { isBox, isMask } from '../core/annotypes/shapes.js';
import type { Tool } from '../core/annotypes/registry.js';
import { blockContextMenu } from '../core/dom.js';
import { notify, type Note } from '../ui/tray.js';
import { setHoveredAnnotation, setPointer } from './drawing.js';
import { clampToImageBounds } from './geometry.js';
import { orderAnnotation } from './panels/ocr.js';
import { grabReach, pickAt, shapeAt, type Picked } from './picking.js';
import { revealPredictions } from './predictionFilter.js';
import { enablePan } from './shared/panning.js';
import { inView } from './state/image.js';
import { shownOtherView } from './state/otherView.js';
import { NO_POINT, pickClass, selectPoint, selection } from './state/selection.js';
import { work } from './state/task.js';
import { inHand } from './state/tool.js';
import { canvas, moveView, onCanvas, toImageCoords, viewport, zoomBy } from './state/view.js';
import { comparing } from './tabs.js';
import { followSelection } from './taskSwitcher.js';
import { grabBox3D } from './tools/box3dHandles.js';
import { dropDraft } from './tools/draft.js';
import { pressBox } from './tools/drawBox.js';
import { pressPoint, pressPolygon, pressPolyline } from './tools/drawPath.js';
import type { Gesture, PointerAt, Press } from './shared/gesture.js';
import { keypointsClick } from './tools/keypoints.js';
import { maskAt, setBrushPointer } from './tools/labelMapView.js';
import { pressPaint, resizeBrush } from './tools/mask.js';
import { grabHandle, insertPoint, panning, pressSelect, selectPicked, turning } from './tools/moveShape.js';
import { deletePointAt } from './tools/points.js';
import { segmentArea } from './tools/sam.js';

const pressOrder: Press = (at) => {
    // Regions by what they cover: their handles reach over the neighbouring lines.
    const clicked = shapeAt(at.canvas);
    if (clicked) {
        followSelection(clicked);
        selectPoint(NO_POINT);
        orderAnnotation(clicked);
    }
    return null;
};

/** What a press does, by the tool in hand; the marks and spans of a video are not for a picture. */
const PRESS: Partial<Record<Tool, Press>> = {
    rect: pressBox,
    box3d: pressBox,
    polygon: pressPolygon,
    polyline: pressPolyline,
    point: pressPoint,
    select: pressSelect,
    order: pressOrder,
    brush: pressPaint('brush'),
    eraser: pressPaint('eraser'),
    fill: pressPaint('fill'),
    keypoints: (at) => {
        keypointsClick(at.image);
        return null;
    },
    magic: (at) => {
        void segmentArea(clampToImageBounds(at.image));
        return null;
    },
};

/** Tools that Ctrl means something else to, or that a click with Ctrl uses like one without. */
const KEEPS_CTRL: readonly Tool[] = ['keypoints', 'order', 'magic'];

/** The tools that draw shapes: the handles of the selected one can be dragged with them in hand. */
const DRAWS: readonly Tool[] = ['rect', 'polygon', 'polyline', 'point', 'keypoints', 'magic'];

/** The tools that use no class: any other draws in one. */
const NEEDS_NO_CLASS: readonly Tool[] = ['select', 'order', 'eraser'];
let noClassNote: Note | null = null;

/** Whether the tool in hand can draw; if not for want of classes, says so. A text line needs none. */
function canDraw(tool: Tool): boolean {
    if (NEEDS_NO_CLASS.includes(tool) || work.type.key === 'text_region' || Object.keys(work.colours).length) return true;
    if (!noClassNote?.element.isConnected) {
        noClassNote = notify({
            tone: 'warn', title: 'This task has no classes yet', body: 'Add one in the project settings, then draw with it.',
        });
    }
    return false;
}

/** What the pointer is doing until its button is let go. */
let gesture: Gesture | null = null;
/** The same while the key that turns a box is held. */
let turningByKey: Gesture | null = null;

/** Turn the selected box with the pointer until `stopRotating`. */
export function startRotating(): void {
    turningByKey = turning();
}

export function stopRotating(): void {
    turningByKey = null;
}

function pointerAt(event: MouseEvent): PointerAt {
    const { left, top } = canvas.getBoundingClientRect();
    const at = { x: event.clientX - left, y: event.clientY - top };
    return { canvas: at, image: toImageCoords(at.x, at.y), alt: event.altKey, ctrl: event.ctrlKey || event.metaKey };
}

/** What someone who may only look has under the pointer: a shape, or a mask of the label map. */
function seenAt(at: PointerAt): Picked | null {
    if (comparing()) return null;
    const mask = maskAt(at.image);
    return pickAt(at.canvas) ?? (mask && { annotation: mask, point: NO_POINT });
}

/** Select what is there, to read of it: a mask with its class, whose pixels then pulse. */
function look(at: PointerAt): void {
    const picked = seenAt(at);
    selectPicked(picked);
    pickClass(picked && isMask(picked.annotation) ? picked.annotation.label : null);
}

function handleMouseDown(event: MouseEvent): void {
    if (event.button !== 0) return;
    // A release that the window was not told of.
    handleMouseUp();
    if (inView.readOnly) {
        const at = pointerAt(event);
        if (seenAt(at)) look(at);
        else gesture = panning(at.canvas, () => look(at));
        return;
    }
    const { tool } = inHand;
    // Drawing a first region reveals this image's predictions under reveal-on-demand.
    if (tool !== 'select' && tool !== 'order') revealPredictions();
    const at = pointerAt(event);
    // A handle on the selected 3D box wins over everything else, including
    // starting a new box: it is a small target deliberately placed on top of
    // the thing it edits, so a click there can only have meant it.
    gesture = grabBox3D(at.image);
    if (gesture) return;
    if (at.ctrl && !KEEPS_CTRL.includes(tool) && insertPoint(at.image)) return;
    if (at.alt && deletePointAt(at.canvas)) return;
    if (!canDraw(tool)) return;
    const press = (): Gesture | null => PRESS[tool]?.(at) ?? null;
    gesture = (DRAWS.includes(tool) && !inHand.draft ? grabHandle(at, () => press()?.end?.()) : null) ?? press();
}

/** The pointer over the selected box's handles says what dragging them does. */
function showCursor(at: PointerAt): void {
    if (inView.readOnly) {
        canvas.style.cursor = seenAt(at) ? 'pointer' : 'default';
        return;
    }
    const box = selection.annotation;
    const handle = box && isBox(box)
        ? obbHandleAt(onCanvas(box), at.canvas, grabReach(), ROTATION_LIFT / viewport.zoom, work.type.rotates) : null;
    canvas.style.cursor = inHand.tool === 'order' ? 'crosshair' : obbCursor(handle);
}

function handleMouseMove(event: MouseEvent): void {
    const at = pointerAt(event);
    setPointer(at.canvas);
    setBrushPointer(at.image);
    setHoveredAnnotation(shapeAt(at.canvas));
    const under = turningByKey ?? gesture;
    if (under) under.move(at);
    else showCursor(at);
}

function handleMouseUp(): void {
    const ended = gesture;
    gesture = null;
    turningByKey = null;
    ended?.end?.();
}

/**
 * Another image, or another task, is about to be in hand: what is being drawn
 * is dropped, and what a drag or a brush did so far stays with this one.
 */
export function letGo(goingTo: 'image' | 'task'): void {
    dropDraft(goingTo);
    handleMouseUp();
    shownOtherView()?.letGo();
}

function handleWheel(event: WheelEvent): void {
    event.preventDefault();
    if ((event.ctrlKey || event.metaKey) && (inHand.tool === 'brush' || inHand.tool === 'eraser')) {
        resizeBrush(event.deltaY < 0 ? 0.02 : -0.02);
    } else {
        // Alt zooms finely.
        const [nearer, further] = event.altKey ? [1.01, 0.99] : [1.1, 0.9];
        zoomBy(event.deltaY > 0 ? further : nearer, pointerAt(event).canvas);
    }
}

export function initAnnotationInteraction(): void {
    enablePan(canvas, viewport, moveView, true);
    canvas.addEventListener('mousedown', handleMouseDown);
    // Hover highlighting only wants events actually over the image.
    canvas.addEventListener('mousemove', handleMouseMove);
    canvas.addEventListener('mouseleave', () => {
        setPointer(null);
        setBrushPointer(null);
    });

    // A gesture, once started, belongs to the window. The canvas has floating
    // panels over it and the image can be smaller than the viewport, so a drag
    // regularly passes outside the canvas -- and every event it missed was a
    // frame the rectangle did not grow. Tracked on the canvas alone, a drag
    // that strayed over the 3D panel finished as a zero-sized box, and one
    // released there never finished at all.
    window.addEventListener('mousemove', (event) => {
        if ((gesture || turningByKey) && event.target !== canvas) handleMouseMove(event);
    });
    window.addEventListener('mouseup', handleMouseUp);
    canvas.addEventListener('wheel', handleWheel);
    blockContextMenu(canvas.closest<HTMLElement>('.image-container'));
}
