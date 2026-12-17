import { viewport, currentImage, currentEditKey, annotations, gridEnabled, gridSize, readOnly, selectedAnnotation, setAnnotations, setSelectedAnnotation, activeType } from './globals.js';
import { drawImage } from './annotationDrawing.js';
import { deleteConfirmed } from './preferences.js';
import { editState, enterState, noteEdit } from './editorSaves.js';
import { axisDirection } from './camera3d.js';
import { updateKeypointsBox } from './annotypes/keypoints.js';
import { updatePolylineBox } from './annotypes/polyline.js';
export function toImageCoords(x, y) {
    return { x: (x - viewport.x) / viewport.zoom, y: (y - viewport.y) / viewport.zoom };
}
export function toCanvasCoords(x, y) {
    return { x: viewport.x + x * viewport.zoom, y: viewport.y + y * viewport.zoom };
}
/** A rectangle or oriented box, in image pixels. */
export function obbOf(annotation) {
    return {
        x: annotation.x ?? 0, y: annotation.y ?? 0,
        width: annotation.width ?? 0, height: annotation.height ?? 0, rotation: annotation.rotation || 0,
    };
}
/** A rectangle or oriented box as the canvas shows it, for its handles. */
export function onCanvas(annotation) {
    const box = obbOf(annotation);
    const topLeft = toCanvasCoords(box.x, box.y);
    return { ...box, x: topLeft.x, y: topLeft.y, width: box.width * viewport.zoom, height: box.height * viewport.zoom };
}
export function clampToImageBounds(point) {
    if (!currentImage)
        return point;
    let snappedPoint = {
        x: Math.max(0, Math.min(point.x, currentImage.width)),
        y: Math.max(0, Math.min(point.y, currentImage.height))
    };
    if (gridEnabled) {
        snappedPoint.x = Math.round(snappedPoint.x / gridSize) * gridSize;
        snappedPoint.y = Math.round(snappedPoint.y / gridSize) * gridSize;
    }
    return snappedPoint;
}
// Calculate the rotated corners of a rectangle
function getRotatedCorners(annotation) {
    const centerX = annotation.x + annotation.width / 2;
    const centerY = annotation.y + annotation.height / 2;
    const rad = (annotation.rotation || 0) * Math.PI / 180;
    const cos = Math.cos(rad);
    const sin = Math.sin(rad);
    const corners = [
        { x: annotation.x, y: annotation.y },
        { x: annotation.x + annotation.width, y: annotation.y },
        { x: annotation.x + annotation.width, y: annotation.y + annotation.height },
        { x: annotation.x, y: annotation.y + annotation.height }
    ];
    return corners.map(corner => {
        const dx = corner.x - centerX;
        const dy = corner.y - centerY;
        return {
            x: centerX + (dx * cos - dy * sin),
            y: centerY + (dx * sin + dy * cos)
        };
    });
}
/** How far to move a span [min, max] into [0, limit]; one too long is aligned at 0. */
function shiftInto(min, max, limit) {
    const shift = max > limit ? limit - max : 0;
    return min + shift < 0 ? -min : shift;
}
/** Keep an annotation on the image: a box by its (rotated) corners, a polygon point by point. */
export function clampAnnotationToBounds(annotation) {
    if (!currentImage)
        return;
    if (annotation.type === 'polygon' || annotation.type === 'polyline') {
        if (annotation.points)
            annotation.points = annotation.points.map(clampToImageBounds);
        if (annotation.type === 'polyline')
            updatePolylineBox(annotation);
        return;
    }
    if (annotation.type === 'point' && annotation.points?.[0]) {
        const point = clampToImageBounds(annotation.points[0]);
        annotation.points = [point];
        annotation.x = point.x;
        annotation.y = point.y;
        return;
    }
    if (annotation.type === 'keypoints' && annotation.keypoints) {
        annotation.keypoints = annotation.keypoints.map(([x, y, v]) => {
            if (v === 0)
                return [x, y, v];
            const point = clampToImageBounds({ x, y });
            return [point.x, point.y, v];
        });
        updateKeypointsBox(annotation);
        return;
    }
    const corners = getRotatedCorners(annotation);
    const xs = corners.map(c => c.x);
    const ys = corners.map(c => c.y);
    annotation.x += shiftInto(Math.min(...xs), Math.max(...xs), currentImage.width);
    annotation.y += shiftInto(Math.min(...ys), Math.max(...ys), currentImage.height);
}
/** The states before the one shown, per image and tab, oldest first. */
const undoStack = {};
/** What undo took back, for redo; any new edit clears it. */
const redoStack = {};
/** Which state of the edits each snapshot is, so going back to it is known for what it is. */
const stateOf = new WeakMap();
const historyListeners = [];
/** Told after an undo, a redo or a jump in the history replaced the annotations. */
export function onHistoryChange(listener) {
    historyListeners.push(listener);
}
function snapshot() {
    const copy = structuredClone(annotations);
    stateOf.set(copy, editState(currentEditKey));
    return copy;
}
/**
 * Begin an edit: the annotation as it stands goes on the undo stack. False
 * when the one in view is not the person's to change (someone else's pass, a
 * comparison): the caller then changes nothing. Every edit starts here.
 */
export function pushToUndoStack() {
    if (!currentEditKey || readOnly)
        return false;
    const stack = undoStack[currentEditKey] ??= [];
    if (stack.length >= 50)
        stack.shift();
    stack.push(snapshot());
    delete redoStack[currentEditKey];
    noteEdit(currentEditKey);
    return true;
}
function restore(state) {
    setAnnotations(state);
    // The last shape, to show its handles; a label map has none.
    const shapes = !activeType.paints;
    setSelectedAnnotation(shapes && state.length > 0 ? state[state.length - 1] : null);
    drawImage();
    for (const listener of historyListeners)
        listener();
}
/** The states of the image in view, oldest first, and which one is shown. */
export function historyStates() {
    const before = undoStack[currentEditKey] ?? [];
    const after = redoStack[currentEditKey] ?? [];
    return { states: [...before, annotations, ...[...after].reverse()], at: before.length };
}
/** Go `steps` forward (or back, when negative) in the history; steps past either end are not taken. */
export function travel(steps) {
    const key = currentEditKey;
    const before = undoStack[key] ??= [];
    const after = redoStack[key] ??= [];
    const [from, to] = steps < 0 ? [before, after] : [after, before];
    const count = Math.min(Math.abs(steps), from.length);
    if (!count)
        return;
    let state = snapshot();
    for (let step = 0; step < count; step++) {
        to.push(state);
        state = from.pop();
    }
    const reached = stateOf.get(state);
    if (reached)
        enterState(key, reached);
    restore(state);
}
/** The editor's undo, redo, delete and duplicate, shared by the toolbar and the keyboard. */
export const undo = () => travel(-1);
export const redo = () => travel(1);
export const undoable = () => (undoStack[currentEditKey]?.length ?? 0) > 0;
export const redoable = () => (redoStack[currentEditKey]?.length ?? 0) > 0;
export async function deleteSelected() {
    const target = selectedAnnotation;
    if (!target || !(await deleteConfirmed(target.label)))
        return;
    // Another image may be in view by now.
    if (!annotations.includes(target) || !pushToUndoStack())
        return;
    setAnnotations(annotations.filter(a => a !== target));
    if (selectedAnnotation === target)
        setSelectedAnnotation(null);
    drawImage();
}
export function duplicateSelected() {
    if (!selectedAnnotation || !pushToUndoStack())
        return;
    const duplicate = duplicateAnnotation(selectedAnnotation);
    setAnnotations([...annotations, duplicate]);
    setSelectedAnnotation(duplicate);
    drawImage();
}
/** A copy of ``annotation`` sized for another image: the pasted end of copy-paste. */
export function scaleAnnotation(annotation, from, to) {
    const sx = to.width / from.width;
    const sy = to.height / from.height;
    const scaled = structuredClone(annotation);
    if (scaled.type === 'rect' || scaled.type === 'obbox') {
        scaled.x *= sx;
        scaled.y *= sy;
        scaled.width *= sx;
        scaled.height *= sy;
    }
    else if (scaled.points) {
        scaled.points = scaled.points.map(p => ({ x: p.x * sx, y: p.y * sy }));
        if (scaled.type === 'polyline')
            updatePolylineBox(scaled);
    }
    if (scaled.type === 'keypoints' && scaled.keypoints) {
        scaled.keypoints = scaled.keypoints.map(([x, y, v]) => [x * sx, y * sy, v]);
        updateKeypointsBox(scaled);
    }
    if (scaled.type === 'point') {
        scaled.x = (scaled.x ?? 0) * sx;
        scaled.y = (scaled.y ?? 0) * sy;
    }
    return scaled;
}
/** A copy of ``annotation`` offset from it and kept on the image. */
export function duplicateAnnotation(annotation) {
    const duplicate = structuredClone(annotation);
    if (duplicate.type === 'rect' || duplicate.type === 'obbox') {
        duplicate.x = Math.max(0, Math.min(1.3 * duplicate.x, currentImage.width - duplicate.width));
        duplicate.y = Math.max(0, Math.min(1.3 * duplicate.y, currentImage.height - duplicate.height));
    }
    else if (duplicate.type === 'polygon' || duplicate.type === 'polyline' || duplicate.type === 'point') {
        if (duplicate.points)
            duplicate.points = duplicate.points.map(clampToImageBounds);
        if (duplicate.type === 'polyline')
            updatePolylineBox(duplicate);
        if (duplicate.type === 'point' && duplicate.points?.[0]) {
            duplicate.x = duplicate.points[0].x;
            duplicate.y = duplicate.points[0].y;
        }
    }
    else if (duplicate.type === 'keypoints' && duplicate.keypoints) {
        duplicate.keypoints = duplicate.keypoints.map(([x, y, v]) => {
            if (v === 0)
                return [x, y, v];
            const point = clampToImageBounds({ x, y });
            return [point.x, point.y, v];
        });
        updateKeypointsBox(duplicate);
    }
    else if (duplicate.box3d) {
        // Beside the original, along its width: the next chair in a row.
        const box = duplicate.box3d;
        const [x, y, z] = axisDirection(box, 'width');
        duplicate.box3d = { ...box, cx: box.cx + x * box.width, cy: box.cy + y * box.width, cz: box.cz + z * box.width };
    }
    return duplicate;
}
//# sourceMappingURL=annotationCore.js.map