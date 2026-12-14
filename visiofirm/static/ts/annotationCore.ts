import { viewport, currentImage, currentImageKey, undoStack, annotations, gridEnabled, gridSize,
         selectedAnnotation, setAnnotations, setSelectedAnnotation, setupType } from './globals.js';
import { drawImage } from './annotationDrawing.js';
import { deleteConfirmed } from './preferences.js';
import { axisDirection } from './camera3d.js';
import type { Obb } from './obbHandles.js';
import type { Annotation, Point } from './types.js';

export function toImageCoords(x: number, y: number): Point {
    return { x: (x - viewport.x) / viewport.zoom, y: (y - viewport.y) / viewport.zoom };
}

export function toCanvasCoords(x: number, y: number): Point {
    return { x: viewport.x + x * viewport.zoom, y: viewport.y + y * viewport.zoom };
}

/** A rectangle or oriented box, in image pixels. */
export function obbOf(annotation: Annotation): Obb {
    return {
        x: annotation.x ?? 0, y: annotation.y ?? 0,
        width: annotation.width ?? 0, height: annotation.height ?? 0, rotation: annotation.rotation || 0,
    };
}

/** A rectangle or oriented box as the canvas shows it, for its handles. */
export function onCanvas(annotation: Annotation): Obb {
    const box = obbOf(annotation);
    const topLeft = toCanvasCoords(box.x, box.y);
    return { ...box, x: topLeft.x, y: topLeft.y, width: box.width * viewport.zoom, height: box.height * viewport.zoom };
}

export function clampToImageBounds(point: Point): Point {
    if (!currentImage) return point;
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
function getRotatedCorners(annotation: Annotation): Point[] {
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
function shiftInto(min: number, max: number, limit: number): number {
    const shift = max > limit ? limit - max : 0;
    return min + shift < 0 ? -min : shift;
}

/** Keep an annotation on the image: a box by its (rotated) corners, a polygon point by point. */
export function clampAnnotationToBounds(annotation: Annotation): void {
    if (!currentImage) return;
    if (annotation.type === 'polygon') {
        annotation.points = annotation.points.map(clampToImageBounds);
        return;
    }
    const corners = getRotatedCorners(annotation);
    const xs = corners.map(c => c.x);
    const ys = corners.map(c => c.y);
    annotation.x += shiftInto(Math.min(...xs), Math.max(...xs), currentImage.width);
    annotation.y += shiftInto(Math.min(...ys), Math.max(...ys), currentImage.height);
}

/** What undo took back, per image, for redo; any new edit clears it. */
const redoStack: Record<string, Annotation[][]> = {};
let historyListener: (() => void) | null = null;

/** Told after an undo or a redo replaced the annotations. */
export function onHistoryChange(listener: () => void): void {
    historyListener = listener;
}

const snapshot = (): Annotation[] => JSON.parse(JSON.stringify(annotations));

export function pushToUndoStack() {
    if (!currentImageKey) return;
    if (!undoStack[currentImageKey]) undoStack[currentImageKey] = [];
    const stack = undoStack[currentImageKey];
    if (stack.length >= 50) stack.shift();
    stack.push(snapshot());
    delete redoStack[currentImageKey];
}

function restore(state: Annotation[]): void {
    setAnnotations(state);
    // The last shape, to show its handles; a label map has none.
    const shapes = setupType !== 'Semantic Segmentation';
    setSelectedAnnotation(shapes && state.length > 0 ? state[state.length - 1] : null);
    drawImage();
    historyListener?.();
}

/** The editor's undo, redo, delete and duplicate, shared by the toolbar and the keyboard. */
export function undo(): void {
    const state = undoStack[currentImageKey]?.pop();
    if (!state) return;
    (redoStack[currentImageKey] ??= []).push(snapshot());
    restore(state);
}

export function redo(): void {
    const state = redoStack[currentImageKey]?.pop();
    if (!state) return;
    undoStack[currentImageKey].push(snapshot());
    restore(state);
}

export function deleteSelected(): void {
    if (!selectedAnnotation || !deleteConfirmed(selectedAnnotation.label)) return;
    pushToUndoStack();
    setAnnotations(annotations.filter(a => a !== selectedAnnotation));
    setSelectedAnnotation(null);
    drawImage();
}

export function duplicateSelected(): void {
    if (!selectedAnnotation) return;
    pushToUndoStack();
    const duplicate = duplicateAnnotation(selectedAnnotation);
    setAnnotations([...annotations, duplicate]);
    setSelectedAnnotation(duplicate);
    drawImage();
}

/** A copy of ``annotation`` sized for another image: the pasted end of copy-paste. */
export function scaleAnnotation(annotation: Annotation, from: { width: number; height: number },
                                to: { width: number; height: number }): Annotation {
    const sx = to.width / from.width;
    const sy = to.height / from.height;
    const scaled = structuredClone(annotation);
    if (scaled.type === 'rect' || scaled.type === 'obbox') {
        scaled.x *= sx;
        scaled.y *= sy;
        scaled.width *= sx;
        scaled.height *= sy;
    } else if (scaled.type === 'polygon') {
        scaled.points = scaled.points.map(p => ({ x: p.x * sx, y: p.y * sy }));
    }
    return scaled;
}

/** A copy of ``annotation`` offset from it and kept on the image. */
export function duplicateAnnotation(annotation: Annotation): Annotation {
    const duplicate = structuredClone(annotation);
    if (duplicate.type === 'rect' || duplicate.type === 'obbox') {
        duplicate.x = Math.max(0, Math.min(1.3 * duplicate.x, currentImage.width - duplicate.width));
        duplicate.y = Math.max(0, Math.min(1.3 * duplicate.y, currentImage.height - duplicate.height));
    } else if (duplicate.type === 'polygon') {
        duplicate.points = duplicate.points.map(clampToImageBounds);
    } else if (duplicate.box3d) {
        // Beside the original, along its width: the next chair in a row.
        const box = duplicate.box3d;
        const [x, y, z] = axisDirection(box, 'width');
        duplicate.box3d = { ...box, cx: box.cx + x * box.width, cy: box.cy + y * box.width, cz: box.cz + z * box.width };
    }
    return duplicate;
}
