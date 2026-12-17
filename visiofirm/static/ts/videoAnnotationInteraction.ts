import { globals, selectAnnotation } from './video_globals.js';
import { blockContextMenu } from './dom.js';
import { enableShiftPan } from './panning.js';
import { updateKeypointsBox } from './annotypes/keypoints.js';
import { keypointHandleAt, videoKeypointsClick } from './videoKeypoints.js';
import {
    toImageCoords,
    clampToImageBounds,
    findAnnotationByPoint,
    resizeAnnotation,
    clampAnnotationToBounds,
    clampPosition,
    toCanvasCoords,
    claim,
} from './video_utils.js';
import type { Annotation, Point } from './types.js';
import type { ViewTransform } from './videoTypes.js';

/** What the canvas needs from the editor around it. */
export interface InteractionHooks {
    draw(): void;
    /** Push the frame's current state onto its undo stack, before a change. */
    snapshot(): void;
    clampView(): void;
    /** The frame's annotations changed: store them and refresh the timeline. */
    edited(): void;
    /** The outline being drawn is finished. */
    commitPolygon(): void;
}

export function setupAnnotationInteractions(hooks: InteractionHooks): void {
    const canvas = globals.canvas;
    if (!canvas) return;

    /** Start moving or resizing a shape; the undo snapshot waits for the first real change. */
    function grab(ann: Annotation, canvasX: number, canvasY: number): void {
        selectAnnotation(ann);
        globals.moved = false;
        globals.lastX = canvasX;
        globals.lastY = canvasY;
    }

    /** The first change to a grabbed shape: snapshot it, and make a tracked box a keyframe. */
    function firstChange(): void {
        if (globals.moved || !globals.selectedAnnotation) return;
        hooks.snapshot();
        claim(globals.selectedAnnotation);
        globals.moved = true;
    }

    function isClickNearPolygonStart(canvasX: number, canvasY: number): boolean {
        if (!globals.currentAnnotation || globals.currentAnnotation.type !== 'polygon') return false;
        if (globals.currentAnnotation.points.length < 3) return false;

        const firstPoint = globals.currentAnnotation.points[0];
        const firstCanvasPoint = toCanvasCoords(firstPoint.x, firstPoint.y, globals.viewport);
        return Math.hypot(canvasX - firstCanvasPoint.x, canvasY - firstCanvasPoint.y) < 12;
    }

    function findClosestHandle(
        canvasX: number, canvasY: number, annotations: Annotation[], viewport: ViewTransform,
    ): { ann: Annotation; index: number } | null {
        let closestDist = Infinity;
        let closestAnn: Annotation | null = null;
        let closestIndex = -1;
        const threshold = 20; // Pixels in canvas space

        // Check finished annotations
        annotations.forEach(ann => {
            if (ann.type === 'keypoints') {
                const joint = keypointHandleAt(ann, canvasX, canvasY);
                if (joint !== null) {
                    const [x, y] = ann.keypoints?.[joint] ?? [0, 0];
                    const canvasPoint = toCanvasCoords(x, y, viewport);
                    const dist = Math.hypot(canvasPoint.x - canvasX, canvasPoint.y - canvasY);
                    if (dist < closestDist) {
                        closestDist = dist;
                        closestAnn = ann;
                        closestIndex = joint;
                    }
                }
                return;
            }
            let handles: Point[] = [];
            if (ann.type === 'rect') {
                handles = [
                    { x: ann.x, y: ann.y },
                    { x: ann.x + ann.width, y: ann.y },
                    { x: ann.x, y: ann.y + ann.height },
                    { x: ann.x + ann.width, y: ann.y + ann.height }
                ];
            } else if (ann.type === 'polygon') {
                handles = ann.points.map(p => ({ x: p.x, y: p.y }));
            }

            handles.forEach((point, idx) => {
                const canvasPoint = toCanvasCoords(point.x, point.y, viewport);
                const dist = Math.hypot(canvasPoint.x - canvasX, canvasPoint.y - canvasY);
                if (dist < closestDist) {
                    closestDist = dist;
                    closestAnn = ann;
                    closestIndex = idx;
                }
            });
        });

        // Also check current unfinished polygon if applicable
        if (globals.currentAnnotation && globals.currentAnnotation.type === 'polygon' && !globals.currentAnnotation.closed) {
            const handles = globals.currentAnnotation.points.map(p => ({ x: p.x, y: p.y }));
            handles.forEach((point, idx) => {
                const canvasPoint = toCanvasCoords(point.x, point.y, viewport);
                const dist = Math.hypot(canvasPoint.x - canvasX, canvasPoint.y - canvasY);
                if (dist < closestDist) {
                    closestDist = dist;
                    closestAnn = globals.currentAnnotation;
                    closestIndex = idx;
                }
            });
        }

        if (closestDist < threshold) {
            return { ann: closestAnn, index: closestIndex };
        }
        return null;
    }

    enableShiftPan(canvas, globals.viewport, () => { hooks.clampView(); hooks.draw(); });
    canvas.addEventListener('mousedown', e => {
        const rect = canvas.getBoundingClientRect();
        const canvasX = e.clientX - rect.left;
        const canvasY = e.clientY - rect.top;
        let imgPoint = toImageCoords(canvasX, canvasY, globals.viewport);
        imgPoint = clampToImageBounds(imgPoint, globals.currentVideo);

        // Prioritize modifying an existing annotation, in any mode
        if (e.button === 0) {
            if (globals.mode === 'polygon' && isClickNearPolygonStart(canvasX, canvasY)) {
                hooks.commitPolygon();
                return;
            }
            if (globals.mode === 'keypoints') {
                videoKeypointsClick(imgPoint);
                hooks.draw();
                return;
            }

            const closestHandle = findClosestHandle(canvasX, canvasY, globals.annotations, globals.viewport);
            if (closestHandle) {
                const { ann, index } = closestHandle;
                grab(ann, canvasX, canvasY);
                globals.selectedPointIndex = index;
                globals.isDragging = true;
                hooks.draw();
                return;
            }

            const ann = findAnnotationByPoint(imgPoint, globals.annotations);
            if (ann) {
                grab(ann, canvasX, canvasY);
                globals.isTranslating = true;
                hooks.draw();
                return;  // Skip mode-specific logic
            }

            // No hit: handle mode-specific actions or deselection
            if (globals.mode === 'select') {
                selectAnnotation(null);
            } else if (globals.mode === 'rect') {
                if (!globals.selectedClass) return;
                hooks.snapshot();
                selectAnnotation(null);  // Deselect any previous
                globals.currentAnnotation = {
                    type: 'rect', x: imgPoint.x, y: imgPoint.y, width: 0, height: 0,
                    label: globals.selectedClass, rotation: 0, isPreannotation: false,
                };
                globals.annotations.push(globals.currentAnnotation);
                globals.isDrawing = true;
                // Record starting image coords for total extent calculation
                globals.startImgX = imgPoint.x;
                globals.startImgY = imgPoint.y;
                globals.lastX = canvasX;
                globals.lastY = canvasY;
            } else if (globals.mode === 'polygon') {
                if (!globals.selectedClass) return;
                const isNewAnnotation = !globals.currentAnnotation;
                if (isNewAnnotation) {
                    selectAnnotation(null);  // Deselect any previous
                    globals.currentAnnotation = {
                        type: 'polygon', points: [], closed: false,
                        label: globals.selectedClass, rotation: 0, isPreannotation: false,
                    };
                }
                globals.currentAnnotation.points.push(imgPoint);
                globals.lastX = canvasX;
                globals.lastY = canvasY;
                globals.previewPoint = null;
            }
        }
        hooks.draw();
    });

    canvas.addEventListener('mousemove', e => {
        const rect = canvas.getBoundingClientRect();
        const canvasX = e.clientX - rect.left;
        const canvasY = e.clientY - rect.top;
        let imgPoint = toImageCoords(canvasX, canvasY, globals.viewport);
        imgPoint = clampToImageBounds(imgPoint, globals.currentVideo);

        if (globals.isDrawing && globals.currentAnnotation) {
            if (globals.currentAnnotation.type === 'rect') {
                const dx = imgPoint.x - globals.startImgX;
                const dy = imgPoint.y - globals.startImgY;
                globals.currentAnnotation.x = Math.min(globals.startImgX, imgPoint.x);
                globals.currentAnnotation.y = Math.min(globals.startImgY, imgPoint.y);
                globals.currentAnnotation.width = Math.abs(dx);
                globals.currentAnnotation.height = Math.abs(dy);
                clampAnnotationToBounds(globals.currentAnnotation, globals.currentVideo);
            }
            hooks.draw();
        } else if (globals.mode === 'polygon' && globals.currentAnnotation && !globals.currentAnnotation.closed) {
            // Set preview point for line preview to mouse
            globals.previewPoint = imgPoint;
            hooks.draw();
        } else if (globals.isDragging && globals.selectedAnnotation) {
            firstChange();
            const dx = (canvasX - globals.lastX) / globals.viewport.zoom;
            const dy = (canvasY - globals.lastY) / globals.viewport.zoom;
            const handleIndex = globals.selectedPointIndex;
            if (globals.selectedAnnotation.type === 'keypoints' && handleIndex >= 0 && globals.selectedAnnotation.keypoints?.[handleIndex]) {
                const [, , v] = globals.selectedAnnotation.keypoints[handleIndex];
                if (v > 0) {
                    globals.selectedAnnotation.keypoints[handleIndex] = [imgPoint.x, imgPoint.y, v];
                    globals.selectedAnnotation.keypoints = globals.selectedAnnotation.keypoints.map(([kx, ky, kv]) => {
                        if (kv === 0) return [kx, ky, kv] as [number, number, 0 | 1 | 2];
                        const clamped = clampToImageBounds({ x: kx, y: ky }, globals.currentVideo);
                        return [clamped.x, clamped.y, kv] as [number, number, 0 | 1 | 2];
                    });
                    updateKeypointsBox(globals.selectedAnnotation);
                }
            } else {
                resizeAnnotation(globals.selectedAnnotation, handleIndex, dx, dy);
                if (globals.selectedAnnotation.type === 'polygon' && handleIndex >= 0) {
                    globals.selectedAnnotation.points[handleIndex] = clampToImageBounds(globals.selectedAnnotation.points[handleIndex], globals.currentVideo);
                } else {
                    clampPosition(globals.selectedAnnotation, globals.currentVideo);
                }
            }
            globals.lastX = canvasX;
            globals.lastY = canvasY;
            hooks.draw();
        } else if (globals.isTranslating && globals.selectedAnnotation) {
            firstChange();
            const dx = (canvasX - globals.lastX) / globals.viewport.zoom;
            const dy = (canvasY - globals.lastY) / globals.viewport.zoom;
            if (globals.selectedAnnotation.type === 'keypoints' && globals.selectedAnnotation.keypoints) {
                globals.selectedAnnotation.keypoints = globals.selectedAnnotation.keypoints.map(([x, y, v]) => {
                    if (v === 0) return [x, y, v] as [number, number, 0 | 1 | 2];
                    const point = clampToImageBounds({ x: x + dx, y: y + dy }, globals.currentVideo);
                    return [point.x, point.y, v] as [number, number, 0 | 1 | 2];
                });
                updateKeypointsBox(globals.selectedAnnotation);
            } else if (globals.selectedAnnotation.type === 'rect') {
                globals.selectedAnnotation.x += dx;
                globals.selectedAnnotation.y += dy;
                // Inline clamping to prevent shrinking: adjust position only, keep size
                const vw = globals.currentVideo.videoWidth;
                const vh = globals.currentVideo.videoHeight;
                const w = globals.selectedAnnotation.width;
                const h = globals.selectedAnnotation.height;
                if (globals.selectedAnnotation.x < 0) {
                    globals.selectedAnnotation.x = 0;
                }
                if (globals.selectedAnnotation.y < 0) {
                    globals.selectedAnnotation.y = 0;
                }
                if (globals.selectedAnnotation.x + w > vw) {
                    globals.selectedAnnotation.x = vw - w;
                }
                if (globals.selectedAnnotation.y + h > vh) {
                    globals.selectedAnnotation.y = vh - h;
                }
            } else if (globals.selectedAnnotation.type === 'polygon') {
                // Translate all points
                globals.selectedAnnotation.points.forEach(p => {
                    p.x += dx;
                    p.y += dy;
                });
                // Aggregate shift to keep shape intact, no deformation
                const vw = globals.currentVideo.videoWidth;
                const vh = globals.currentVideo.videoHeight;
                let minX = Math.min(...globals.selectedAnnotation.points.map(p => p.x));
                let maxX = Math.max(...globals.selectedAnnotation.points.map(p => p.x));
                let minY = Math.min(...globals.selectedAnnotation.points.map(p => p.y));
                let maxY = Math.max(...globals.selectedAnnotation.points.map(p => p.y));
                if (minX < 0) {
                    const shiftX = -minX;
                    globals.selectedAnnotation.points.forEach(p => p.x += shiftX);
                }
                if (maxX > vw) {
                    const shiftX = vw - maxX;
                    globals.selectedAnnotation.points.forEach(p => p.x += shiftX);
                }
                if (minY < 0) {
                    const shiftY = -minY;
                    globals.selectedAnnotation.points.forEach(p => p.y += shiftY);
                }
                if (maxY > vh) {
                    const shiftY = vh - maxY;
                    globals.selectedAnnotation.points.forEach(p => p.y += shiftY);
                }
            }
            globals.lastX = canvasX;
            globals.lastY = canvasY;
            hooks.draw();
        }
        globals.lastX = canvasX;
        globals.lastY = canvasY;
    });

    window.addEventListener('mouseup', () => {
        if (globals.isDrawing) {
            if (globals.currentAnnotation && globals.currentAnnotation.type === 'rect') {
                clampAnnotationToBounds(globals.currentAnnotation, globals.currentVideo);
                if (globals.currentAnnotation.width < 1 || globals.currentAnnotation.height < 1) {
                    // A click, not a box: take it and its snapshot back out.
                    globals.annotations.splice(globals.annotations.indexOf(globals.currentAnnotation), 1);
                    globals.undoStack[globals.currentFrameIndex]?.pop();
                } else {
                    hooks.edited();
                }
            }
            globals.currentAnnotation = null;
            globals.isDrawing = false;
            hooks.draw();
        }
        if ((globals.isDragging || globals.isTranslating) && globals.moved) hooks.edited();
        globals.isDragging = false;
        globals.isTranslating = false;
        globals.moved = false;
    });

    // Zoom with wheel
    canvas.addEventListener('wheel', e => {
        e.preventDefault();
        const rect = canvas.getBoundingClientRect();
        const mouseX = e.clientX - rect.left;
        const mouseY = e.clientY - rect.top;
        const oldZoom = globals.viewport.zoom;
        globals.viewport.zoom *= e.deltaY < 0 ? 1.1 : 0.9;
        globals.viewport.zoom = Math.min(Math.max(globals.viewport.minZoom, globals.viewport.zoom), globals.viewport.maxZoom);
        const factor = globals.viewport.zoom / oldZoom;
        globals.viewport.x = mouseX - (mouseX - globals.viewport.x) * factor;
        globals.viewport.y = mouseY - (mouseY - globals.viewport.y) * factor;
        hooks.clampView();
        hooks.draw();
    }, { passive: false });

    blockContextMenu(canvas.closest('.vv-stage'));
}
