import type { Annotation, Box3D, Point } from './types.js';
import { 
    canvas,
    viewport,
    currentImage,
    mode,
    annotations,
    currentAnnotation,
    isDrawing,
    isDragging,
    startX,
    startY,
    selectedAnnotation,
    selectedPointIndex,
    activeType,
    claim,
    typeOf,
    setIsDrawing,
    setCurrentAnnotation,
    setIsDragging,
    setStartX,
    setStartY,
    setSelectedAnnotation,
    setSelectedPointIndex,
    isRotating,
    setIsRotating,
    selectedClass,
    isAnnotationPickable,
    readOnly,
    currentEditKey,
} from './globals.js';
import { followSelection } from './editorTasks.js';
import { orderAnnotation, readRegionFor } from './ocrPanel.js';
import { drawImage } from './annotationDrawing.js';
import { setHoveredAnnotation, setPointer } from './annotationDrawing.js';
import { preferences } from './preferences.js';
import { toImageCoords, toCanvasCoords, clampToImageBounds, pushToUndoStack, clampAnnotationToBounds, obbOf, onCanvas } from './annotationCore.js';
import { enableShiftPan } from './panning.js';
import { ROTATION_HANDLE, ROTATION_LIFT, obbCursor, obbHandleAt, obbRotationTowards, resizeObb } from './obbHandles.js';
import { segmentArea } from './sam.js';
import { revealPredictions } from './predictionFilter.js';
import { axisDirection, handles, project, silhouetteContains, withField, type Handle } from './camera3d.js';
import { adopt, markBox3DEdited } from './viewModes.js';
import { liftToBox3D, type LiftRegion } from './box3dLift.js';
import { blockContextMenu } from './dom.js';
import { keypointsClick } from './keypointsTool.js';
import { keypointsBounds, updateKeypointsBox } from './annotypes/keypoints.js';
import { updatePolylineBox } from './annotypes/polyline.js';
import {
    continueStroke, endStroke, isPaintTool, isStroking, paintPolygon, resizeBrush, setMaskPointer, startStroke,
} from './maskEditor.js';

/**
 * A drag on one of a 3D box's handles.
 *
 * Held here rather than in globals because it lives for exactly one gesture
 * and nothing outside this module has any business reading it.
 */
interface Box3DDrag {
    annotation: Annotation;
    handle: Handle;
    /** Where the pointer went down, in image pixels. */
    start: Point;
    /** The box as it was then; every move is applied to this, not compounded. */
    box: Box3D;
    moved: boolean;
}

let box3dDrag: Box3DDrag | null = null;

/** How close to a handle a click counts, in image pixels. */
const HANDLE_GRAB = 9;

/** How close to a box or polygon handle a click counts, in screen pixels: at least the handle drawn. */
function grabReach(): number {
    return Math.max(12, preferences.handle_size + 2);
}

/** The handle under an image-space point, if any. */
function handleAt(annotation: Annotation | null, point: Point): Handle | null {
    if (annotation?.type !== 'box3d' || !annotation.box3d) return null;
    const reach = HANDLE_GRAB / Math.max(viewport.zoom, 0.01);
    for (const handle of handles(annotation.box3d)) {
        if (Math.hypot(handle.at.x - point.x, handle.at.y - point.y) <= reach) return handle;
    }
    return null;
}

/**
 * Apply a handle drag.
 *
 * A face handle moves along its own axis: the pointer's travel is projected
 * onto the direction a metre of that axis takes on screen, which is what
 * makes the face keep up with the cursor at any distance or zoom. Moving a
 * face by `m` grows the extent by `m` and shifts the centre by half of it,
 * so the opposite face stays put -- push the top down and the bottom does
 * not rise to meet it.
 */
function dragBox3DHandle(point: Point): void {
    const { annotation, handle, start, box } = box3dDrag;
    const travel = { x: point.x - start.x, y: point.y - start.y };

    if (handle.axis === 'yaw') {
        const pivot = project([box.cx, box.cy, box.cz]);
        if (!pivot) return;
        const angleOf = (p: Point) => Math.atan2(p.y - pivot.y, p.x - pivot.x);
        annotation.box3d = { ...box, yaw: box.yaw + (angleOf(point) - angleOf(start)) };
        return;
    }

    const scale = Math.hypot(handle.perMetre.x, handle.perMetre.y);
    if (scale < 1e-6) return;
    const metres = (travel.x * handle.perMetre.x + travel.y * handle.perMetre.y) / (scale * scale);

    const extent = Math.max(0.05, box[handle.axis] + metres);
    const shift = (extent - box[handle.axis]) / 2 * handle.side;
    const unit = axisDirection(box, handle.axis);
    annotation.box3d = {
        ...withField(box, handle.axis, extent),
        cx: box.cx + unit[0] * shift,
        cy: box.cy + unit[1] * shift,
        cz: Math.max(0.05, box.cz + unit[2] * shift),
    };
}

function getMousePos(canvas: HTMLCanvasElement, e: MouseEvent): Point {
    const rect = canvas.getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
}

function isPointInAnnotation(point: Point, annotation: Annotation): boolean {
    const imgPoint = toImageCoords(point.x, point.y);
    if (annotation.type === 'rect' || annotation.type === 'obbox') {
        const centerX = annotation.x + annotation.width / 2;
        const centerY = annotation.y + annotation.height / 2;
        const dx = imgPoint.x - centerX;
        const dy = imgPoint.y - centerY;
        const rad = (annotation.rotation || 0) * Math.PI / 180;
        const cos = Math.cos(rad);
        const sin = Math.sin(rad);
        const localX = dx * cos - dy * sin;
        const localY = dx * sin + dy * cos;
        const halfW = annotation.width / 2;
        const halfH = annotation.height / 2;
        return localX >= -halfW && localX <= halfW && localY >= -halfH && localY <= halfH;
    } else if (annotation.type === 'box3d') {
        return annotation.box3d
            ? silhouetteContains(annotation.box3d, imgPoint.x, imgPoint.y)
            : false;
    } else if (annotation.type === 'polygon') {
        let inside = false;
        for (let i = 0, j = annotation.points.length - 1; i < annotation.points.length; j = i++) {
            const xi = annotation.points[i].x, yi = annotation.points[i].y;
            const xj = annotation.points[j].x, yj = annotation.points[j].y;
            const intersect = ((yi > imgPoint.y) !== (yj > imgPoint.y)) &&
                (imgPoint.x < (xj - xi) * (imgPoint.y - yi) / (yj - yi) + xi);
            if (intersect) inside = !inside;
        }
        return inside;
    } else if (annotation.type === 'polyline' && annotation.points?.length) {
        const tolerance = Math.max(5, grabReach() / Math.max(viewport.zoom, 0.01));
        for (let i = 0; i < annotation.points.length - 1; i++) {
            if (pointLineDistance(imgPoint, annotation.points[i], annotation.points[i + 1]) <= tolerance) return true;
        }
        return annotation.points.some((p) => Math.hypot(p.x - imgPoint.x, p.y - imgPoint.y) <= tolerance);
    } else if (annotation.type === 'point' && annotation.points?.[0]) {
        const p = annotation.points[0];
        const tolerance = Math.max(6, grabReach() / Math.max(viewport.zoom, 0.01));
        return Math.hypot(p.x - imgPoint.x, p.y - imgPoint.y) <= tolerance;
    } else if (annotation.type === 'keypoints' && annotation.keypoints?.length) {
        const tolerance = Math.max(5, grabReach() / Math.max(viewport.zoom, 0.01));
        if (annotation.keypoints.some(([x, y, v]) => v > 0 && Math.hypot(x - imgPoint.x, y - imgPoint.y) <= tolerance)) {
            return true;
        }
        return Number.isFinite(annotation.x) && annotation.width > 0
            && annotation.x <= imgPoint.x && imgPoint.x <= annotation.x + annotation.width
            && annotation.y <= imgPoint.y && imgPoint.y <= annotation.y + annotation.height;
    }
    return false;
}

/** What the drag in hand moves, and whether the state before it is on the undo stack: it goes there with the first move, as a click changes nothing. */
let dragged = { item: '', kept: false };

function beginDrag(): void {
    dragged = { item: currentEditKey, kept: false };
}

/** Keep the state before the drag; false when it may not change what is in view, or that is another image by now. */
function keepForUndo(): boolean {
    if (dragged.item !== currentEditKey) return false;
    dragged.kept ||= pushToUndoStack();
    return dragged.kept;
}

/** Turn the selected box with the pointer until `stopRotating`. */
export function startRotating(): void {
    beginDrag();
    setIsRotating(true);
}

function findSelectedAnnotation(point: Point): Annotation | null {
    for (let i = annotations.length - 1; i >= 0; i--) {
        const annotation = annotations[i];
        if (!isAnnotationPickable(annotation)) continue; // Hidden, or another task's
        if (annotation.type === 'rect' || annotation.type === 'obbox') {
            const handle = obbHandleAt(onCanvas(annotation), point, grabReach(), ROTATION_LIFT / viewport.zoom,
                                       typeOf(annotation).rotates);
            if (handle !== null) {
                setSelectedAnnotation(annotation);
                setSelectedPointIndex(handle);
                if (handle === ROTATION_HANDLE) setIsRotating(true);
                return annotation;
            }
        } else if ((annotation.type === 'polygon' || annotation.type === 'polyline') && annotation.points) {
            for (let j = 0; j < annotation.points.length; j++) {
                const p = toCanvasCoords(annotation.points[j].x, annotation.points[j].y);
                const distance = Math.sqrt(Math.pow(point.x - p.x, 2) + Math.pow(point.y - p.y, 2));
                if (distance < grabReach()) {
                    setSelectedAnnotation(annotation);
                    setSelectedPointIndex(j);
                    return annotation;
                }
            }
        } else if (annotation.type === 'keypoints' && annotation.keypoints) {
            for (let j = 0; j < annotation.keypoints.length; j++) {
                const [x, y, v] = annotation.keypoints[j];
                if (v === 0) continue;
                const p = toCanvasCoords(x, y);
                if (Math.hypot(point.x - p.x, point.y - p.y) < grabReach()) {
                    setSelectedAnnotation(annotation);
                    setSelectedPointIndex(j);
                    return annotation;
                }
            }
        } else if (annotation.type === 'point' && annotation.points?.[0]) {
            const p = toCanvasCoords(annotation.points[0].x, annotation.points[0].y);
            if (Math.hypot(point.x - p.x, point.y - p.y) < grabReach()) {
                setSelectedAnnotation(annotation);
                setSelectedPointIndex(0);
                return annotation;
            }
        }
    }
    for (let i = annotations.length - 1; i >= 0; i--) {
        const annotation = annotations[i];
        if (!isAnnotationPickable(annotation)) continue; // Hidden, or another task's
        if (isPointInAnnotation(point, annotation)) {
            followSelection(annotation);
            setSelectedAnnotation(annotation);
            setSelectedPointIndex(annotation.type === 'point' ? 0 : -1);
            return annotation;
        }
    }
    return null;
}

function findHoveredAnnotation(point: Point): Annotation | null {
    for (let i = annotations.length - 1; i >= 0; i--) {
        const annotation = annotations[i];
        if (!isAnnotationPickable(annotation)) continue; // Hidden, or another task's
        if (isPointInAnnotation(point, annotation)) {
            return annotation;
        }
    }
    return null;
}

function findClosestPolygonSegment(polygon: Annotation, point: Point) {
    let minDist = Infinity;
    let closestSegment = -1;
    for (let i = 0; i < polygon.points.length - 1; i++) {
        const p1 = polygon.points[i];
        const p2 = polygon.points[i + 1];
        const dist = pointLineDistance(point, p1, p2);
        if (dist < minDist) {
            minDist = dist;
            closestSegment = i;
        }
    }
    if (polygon.closed && polygon.points.length > 2) {
        const dist = pointLineDistance(point, polygon.points[polygon.points.length - 1], polygon.points[0]);
        if (dist < minDist) {
            minDist = dist;
            closestSegment = polygon.points.length - 1;
        }
    }
    return closestSegment;
}

function pointLineDistance(point: Point, lineStart: Point, lineEnd: Point): number {
    const dx = lineEnd.x - lineStart.x;
    const dy = lineEnd.y - lineStart.y;
    const lenSquared = dx * dx + dy * dy;
    if (lenSquared === 0) return Math.sqrt(Math.pow(point.x - lineStart.x, 2) + Math.pow(point.y - lineStart.y, 2));
    let t = ((point.x - lineStart.x) * dx + (point.y - lineStart.y) * dy) / lenSquared;
    t = Math.max(0, Math.min(1, t));
    const nearestX = lineStart.x + t * dx;
    const nearestY = lineStart.y + t * dy;
    return Math.sqrt(Math.pow(point.x - nearestX, 2) + Math.pow(point.y - nearestY, 2));
}

function handleMouseDown(e: MouseEvent): void {
    // Someone else's annotation: it pans and zooms, nothing more.
    if (readOnly) return;
    // Drawing a first region reveals this image's predictions under reveal-on-demand.
    if (e.button === 0 && mode !== 'select' && mode !== 'order') revealPredictions();
    const pos = getMousePos(canvas, e);
    const imgPos = toImageCoords(pos.x, pos.y);

    // A handle on the selected 3D box wins over everything else, including
    // starting a new box: it is a small target deliberately placed on top of
    // the thing it edits, so a click there can only have meant it.
    if (e.button === 0) {
        const grabbed = handleAt(selectedAnnotation, imgPos);
        if (grabbed) {
            if (!pushToUndoStack()) return;
            box3dDrag = {
                annotation: selectedAnnotation,
                handle: grabbed,
                start: imgPos,
                box: { ...selectedAnnotation.box3d },
                moved: false,
            };
            return;
        }
    }

    if (mode === 'keypoints' && e.button === 0) {
        keypointsClick(imgPos);
        return;
    }

    if (mode === 'order' && e.button === 0) {
        // Regions by what they cover: their handles reach over the neighbouring lines.
        const clicked = findHoveredAnnotation(pos);
        if (clicked) {
            followSelection(clicked);
            setSelectedPointIndex(-1);
            orderAnnotation(clicked);
        }
        drawImage();
        return;
    }

    if (mode === 'magic' && e.button === 0) {
        const clampedPos = clampToImageBounds(imgPos);
        segmentArea(clampedPos);
        return;
    }

    // Ctrl+click with a polygon or polyline selected inserts a point into its nearest edge.
    if (e.button === 0 && e.ctrlKey && selectedAnnotation
        && (selectedAnnotation.type === 'polygon' || selectedAnnotation.type === 'polyline')
        && selectedAnnotation.points) {
        if (!pushToUndoStack()) return;
        const segmentIndex = findClosestPolygonSegment(selectedAnnotation, imgPos);
        const point = clampToImageBounds(imgPos);
        if (segmentIndex >= 0) selectedAnnotation.points.splice(segmentIndex + 1, 0, point);
        else selectedAnnotation.points.push(point);
        if (selectedAnnotation.type === 'polyline') updatePolylineBox(selectedAnnotation);
        drawImage();
        return;
    }

    if (isPaintTool(mode) && e.button === 0) {
        startStroke(mode, clampToImageBounds(imgPos));
        drawImage();
        return;
    }

    if ((mode === 'rect' || mode === 'box3d') && e.button === 0) {
        setIsDrawing(true);
        const clampedPos = clampToImageBounds(imgPos);
        if (e.altKey && activeType.rotates) {
            if (selectedAnnotation && (selectedAnnotation.type === 'rect' || selectedAnnotation.type === 'obbox')) {
                setIsDragging(true);
                setStartX(pos.x);
                setStartY(pos.y);
                return;
            }
        } else {
            setCurrentAnnotation({
                type: activeType.rotates ? 'obbox' : 'rect',
                origX: clampedPos.x,
                origY: clampedPos.y,
                x: clampedPos.x,
                y: clampedPos.y,
                width: 0,
                height: 0,
                rotation: 0,
                label: selectedClass ?? (activeType.key === 'text_region' ? 'text' : selectedClass),
                isPreannotation: false,
            });
        }
    }

    else if (mode === 'polygon' && e.button === 0) {
        if (!currentAnnotation) {
            setCurrentAnnotation({
                type: 'polygon',
                points: [clampToImageBounds(imgPos)],
                closed: false,
                label: selectedClass ?? (activeType.key === 'text_region' ? 'text' : selectedClass),
                rotation: 0,
                isPreannotation: false,
            });
        } else {
            const firstPoint = currentAnnotation.points[0];
            const firstCanvasPoint = toCanvasCoords(firstPoint.x, firstPoint.y);
            if (Math.abs(pos.x - firstCanvasPoint.x) < 10 && Math.abs(pos.y - firstCanvasPoint.y) < 10) {
                commitPolygon();
            } else {
                currentAnnotation.points.push(clampToImageBounds(imgPos));
            }
        }
        drawImage();
    }

    else if (mode === 'polyline' && e.button === 0) {
        if (!currentAnnotation) {
            setCurrentAnnotation({
                type: 'polyline',
                points: [clampToImageBounds(imgPos)],
                closed: false,
                label: selectedClass,
                rotation: 0,
                isPreannotation: false,
            });
        } else if (currentAnnotation.points.length >= 2) {
            const first = toCanvasCoords(currentAnnotation.points[0].x, currentAnnotation.points[0].y);
            if (Math.hypot(pos.x - first.x, pos.y - first.y) < 10) commitPolyline();
            else currentAnnotation.points.push(clampToImageBounds(imgPos));
        } else {
            currentAnnotation.points.push(clampToImageBounds(imgPos));
        }
        drawImage();
    }

    else if (mode === 'point' && e.button === 0) {
        const clampedPos = clampToImageBounds(imgPos);
        const point: Annotation = {
            type: 'point', label: selectedClass ?? '', rotation: 0, isPreannotation: false,
            x: clampedPos.x, y: clampedPos.y,
            points: [{ x: clampedPos.x, y: clampedPos.y }],
        };
        if (!pushToUndoStack()) return;
        annotations.push(claim(point));
        setSelectedAnnotation(point);
        drawImage();
    }

    else if (mode === 'select' && e.button === 0) {
        const clickedAnnotation = findSelectedAnnotation(pos);
        if (clickedAnnotation) {
            followSelection(clickedAnnotation);
            setSelectedAnnotation(clickedAnnotation);
            setIsDragging(true);
            setStartX(pos.x);
            setStartY(pos.y);
            beginDrag();
        } else {
            setSelectedAnnotation(null);
            setSelectedPointIndex(-1);
        }
        drawImage();
    }
}

function handleMouseMove(e: MouseEvent): void {
    const pos = getMousePos(canvas, e);
    const imgPos = toImageCoords(pos.x, pos.y);
    setPointer(pos);
    setMaskPointer(imgPos);

    if (isStroking()) {
        continueStroke(clampToImageBounds(imgPos));
        drawImage();
        return;
    }

    // The next image came in while the handle was held: the drag ended with the one before.
    if (box3dDrag && !annotations.includes(box3dDrag.annotation)) box3dDrag = null;
    if (box3dDrag) {
        if (!box3dDrag.moved) {
            // The first move is when a press on a handle becomes an edit.
            box3dDrag.moved = true;
            adopt(box3dDrag.annotation);
        }
        dragBox3DHandle(imgPos);
        // Re-announce the selection so the panel's numbers follow the drag.
        setSelectedAnnotation(box3dDrag.annotation);
        drawImage();
        return;
    }

    // Update hovered annotation for tooltip
    const hovered = findHoveredAnnotation(pos);
    setHoveredAnnotation(hovered);
    drawImage();

    if (isRotating && selectedAnnotation && (selectedAnnotation.type === 'rect' || selectedAnnotation.type === 'obbox')) {
        if (!keepForUndo()) return;
        selectedAnnotation.rotation = obbRotationTowards(obbOf(selectedAnnotation), imgPos);
        drawImage();
        return;
    }
    else if ((mode === 'rect' || mode === 'box3d') && isDrawing && currentAnnotation) {
        const clampedPos = clampToImageBounds(imgPos);
        const newX = Math.min(currentAnnotation.origX, clampedPos.x);
        const newY = Math.min(currentAnnotation.origY, clampedPos.y);
        const newWidth = Math.abs(clampedPos.x - currentAnnotation.origX);
        const newHeight = Math.abs(clampedPos.y - currentAnnotation.origY);
        currentAnnotation.x = newX;
        currentAnnotation.y = newY;
        currentAnnotation.width = newWidth;
        currentAnnotation.height = newHeight;
        drawImage();
    }
    else if (isDragging && selectedAnnotation) {
        const dx = (pos.x - startX) / viewport.zoom;
        const dy = (pos.y - startY) / viewport.zoom;

        if (mode === 'select') {
            if (!dx && !dy) return;
            if (!keepForUndo()) return;
            if (selectedAnnotation.type === 'rect' || selectedAnnotation.type === 'obbox') {
                if (selectedPointIndex >= 0) {
                    const clampedPos = clampToImageBounds(imgPos);

                    if (activeType.rotates) {
                        Object.assign(selectedAnnotation, resizeObb(obbOf(selectedAnnotation), selectedPointIndex, clampedPos, 1));
                        clampAnnotationToBounds(selectedAnnotation);
                    } else {
                        const initialWidth = selectedAnnotation.width;
                        const initialHeight = selectedAnnotation.height;
                        const initialX = selectedAnnotation.x;
                        const initialY = selectedAnnotation.y;

                        switch (selectedPointIndex) {
                            case 0:
                                selectedAnnotation.x = clampedPos.x;
                                selectedAnnotation.y = clampedPos.y;
                                selectedAnnotation.width = initialWidth + (initialX - clampedPos.x);
                                selectedAnnotation.height = initialHeight + (initialY - clampedPos.y);
                                break;
                            case 1:
                                selectedAnnotation.y = clampedPos.y;
                                selectedAnnotation.width = clampedPos.x - initialX;
                                selectedAnnotation.height = initialHeight + (initialY - clampedPos.y);
                                break;
                            case 2:
                                selectedAnnotation.x = clampedPos.x;
                                selectedAnnotation.width = initialWidth + (initialX - clampedPos.x);
                                selectedAnnotation.height = clampedPos.y - initialY;
                                break;
                            case 3:
                                selectedAnnotation.width = clampedPos.x - initialX;
                                selectedAnnotation.height = clampedPos.y - initialY;
                                break;
                            case 4:
                                selectedAnnotation.y = Math.max(0, Math.min(clampedPos.y, initialY + initialHeight));
                                selectedAnnotation.height = Math.abs(selectedAnnotation.y - (initialY + initialHeight));
                                break;
                            case 5:
                                selectedAnnotation.height = Math.max(0, clampedPos.y - initialY);
                                break;
                            case 6:
                                selectedAnnotation.x = Math.max(0, Math.min(clampedPos.x, initialX + initialWidth));
                                selectedAnnotation.width = Math.abs(selectedAnnotation.x - (initialX + initialWidth));
                                break;
                            case 7:
                                selectedAnnotation.width = Math.max(0, clampedPos.x - initialX);
                                break;
                        }

                        if (selectedAnnotation.width < 0) {
                            selectedAnnotation.x += selectedAnnotation.width;
                            selectedAnnotation.width = Math.abs(selectedAnnotation.width);
                        }
                        if (selectedAnnotation.height < 0) {
                            selectedAnnotation.y += selectedAnnotation.height;
                            selectedAnnotation.height = Math.abs(selectedAnnotation.height);
                        }
                    }
                } else {
                    selectedAnnotation.x += dx;
                    selectedAnnotation.y += dy;
                    clampAnnotationToBounds(selectedAnnotation);
                }
            } else if (selectedAnnotation.type === 'polygon') {
                if (selectedPointIndex >= 0) {
                    selectedAnnotation.points[selectedPointIndex] = clampToImageBounds(imgPos);
                } else {
                    const xs = selectedAnnotation.points.map(p => p.x);
                    const ys = selectedAnnotation.points.map(p => p.y);
                    const minX = Math.min(...xs);
                    const maxX = Math.max(...xs);
                    const minY = Math.min(...ys);
                    const maxY = Math.max(...ys);
                    const bboxWidth = maxX - minX;
                    const bboxHeight = maxY - minY;
            
                    const newMinX = minX + dx;
                    const newMinY = minY + dy;
                    const clampedMinX = Math.max(0, Math.min(newMinX, currentImage.width - bboxWidth));
                    const clampedMinY = Math.max(0, Math.min(newMinY, currentImage.height - bboxHeight));
                    const adjustedDx = clampedMinX - minX;
                    const adjustedDy = clampedMinY - minY;
            
                    selectedAnnotation.points = selectedAnnotation.points.map(p => ({
                        x: p.x + adjustedDx,
                        y: p.y + adjustedDy
                    }));
                }
            } else if (selectedAnnotation.type === 'polyline' && selectedAnnotation.points) {
                if (selectedPointIndex >= 0 && selectedAnnotation.points[selectedPointIndex]) {
                    selectedAnnotation.points[selectedPointIndex] = clampToImageBounds(imgPos);
                } else if (selectedAnnotation.points.length) {
                    const xs = selectedAnnotation.points.map(p => p.x);
                    const ys = selectedAnnotation.points.map(p => p.y);
                    const minX = Math.min(...xs), maxX = Math.max(...xs);
                    const minY = Math.min(...ys), maxY = Math.max(...ys);
                    const moveX = Math.max(-minX, Math.min(dx, currentImage.width - maxX));
                    const moveY = Math.max(-minY, Math.min(dy, currentImage.height - maxY));
                    selectedAnnotation.points = selectedAnnotation.points.map(p => ({
                        x: p.x + moveX, y: p.y + moveY,
                    }));
                }
                updatePolylineBox(selectedAnnotation);
            } else if (selectedAnnotation.type === 'point' && selectedAnnotation.points?.[0]) {
                const p = clampToImageBounds(imgPos);
                selectedAnnotation.points[0] = p;
                selectedAnnotation.x = p.x;
                selectedAnnotation.y = p.y;
            } else if (selectedAnnotation.type === 'keypoints' && selectedAnnotation.keypoints) {
                const kps = selectedAnnotation.keypoints;
                if (selectedPointIndex >= 0 && kps[selectedPointIndex]) {
                    const p = clampToImageBounds(imgPos);
                    kps[selectedPointIndex] = [p.x, p.y, kps[selectedPointIndex][2]] as [number, number, 0 | 1 | 2];
                } else {
                    const box = keypointsBounds(kps);
                    if (box) {
                        const moveX = Math.max(-box.x, Math.min(dx, currentImage.width - (box.x + box.width)));
                        const moveY = Math.max(-box.y, Math.min(dy, currentImage.height - (box.y + box.height)));
                        kps.forEach(([x, y, v], index) => {
                            if (v > 0) kps[index] = [x + moveX, y + moveY, v] as [number, number, 0 | 1 | 2];
                        });
                    }
                }
                updateKeypointsBox(selectedAnnotation);
            }
            setStartX(pos.x);
            setStartY(pos.y);
            drawImage();
        } else if (mode === 'rect' && activeType.rotates) {
            const centerX = toCanvasCoords(selectedAnnotation.x + selectedAnnotation.width / 2, selectedAnnotation.y + selectedAnnotation.height / 2).x;
            const centerY = toCanvasCoords(selectedAnnotation.x + selectedAnnotation.width / 2, selectedAnnotation.y + selectedAnnotation.height / 2).y;
            const dx = pos.x - centerX;
            const dy = pos.y - centerY;
            selectedAnnotation.rotation = Math.atan2(dy, dx) * 180 / Math.PI + 90;
            drawImage();
        }
    } else {
        canvas.style.cursor = mode === 'order' ? 'crosshair' : 'default';
        if (mode !== 'order' && selectedAnnotation
            && (selectedAnnotation.type === 'rect' || selectedAnnotation.type === 'obbox')) {
            canvas.style.cursor = obbCursor(obbHandleAt(onCanvas(selectedAnnotation), pos, grabReach(),
                                                        ROTATION_LIFT / viewport.zoom, activeType.rotates));
        }
    }
}

function handleMouseUp(e: MouseEvent): void {
    endStroke();
    if (box3dDrag) {
        // A press and release with no movement in between changed nothing.
        // Kept selected, so not saved yet: it is when the annotator moves on.
        if (box3dDrag.moved) markBox3DEdited();
        box3dDrag = null;
        drawImage();
    }
    if ((mode === 'rect' || mode === 'box3d') && isDrawing && currentAnnotation) {
        const big = Math.abs(currentAnnotation.width) > 5 && Math.abs(currentAnnotation.height) > 5;
        if (big && mode === 'box3d') {
            void liftToBox3D(currentAnnotation as LiftRegion, currentAnnotation.label);
        } else if (big && pushToUndoStack()) {
            const made = claim(currentAnnotation);
            annotations.push(made);
            if (activeType.key === 'text_region') {
                setSelectedAnnotation(made);
                void readRegionFor(made);
            }
        }
        setCurrentAnnotation(null);
        setIsDrawing(false);
        drawImage();
    }
    setIsDragging(false);
    setIsRotating(false);
}

function handleWheel(e: WheelEvent): void {
    e.preventDefault();
    if (e.ctrlKey && (mode === 'brush' || mode === 'eraser')) {
        resizeBrush(e.deltaY < 0 ? 0.02 : -0.02);
        drawImage();
        return;
    }
    const pos = getMousePos(canvas, e);
    const imgPos = toImageCoords(pos.x, pos.y);
    let zoomFactor = e.altKey ? (e.deltaY > 0 ? 0.99 : 1.01) : (e.deltaY > 0 ? 0.9 : 1.1);
    const newZoom = Math.max(viewport.minZoom, Math.min(viewport.maxZoom, viewport.zoom * zoomFactor));
    viewport.x = pos.x - imgPos.x * newZoom;
    viewport.y = pos.y - imgPos.y * newZoom;
    viewport.zoom = newZoom;
    drawImage();
}

/**
 * Finish the polygon being drawn: on a semantic project its outline is painted
 * into the label map, elsewhere it becomes an annotation, selected. Fewer than
 * three points are dropped.
 */
export function commitPolygon(): void {
    const drawn = currentAnnotation;
    const points = drawn?.points ?? [];
    setCurrentAnnotation(null);
    if (drawn && points.length > 2) {
        if (activeType.paints) {
            paintPolygon(points);
        } else if (pushToUndoStack()) {
            drawn.closed = true;
            annotations.push(claim(drawn));
            setSelectedAnnotation(drawn);
            if (activeType.key === 'text_region') void readRegionFor(drawn);
        }
    }
    drawImage();
}

/** Finish the polyline being drawn: two or more points become an annotation, selected. */
export function commitPolyline(): void {
    const drawn = currentAnnotation;
    const points = drawn?.points ?? [];
    setCurrentAnnotation(null);
    if (drawn && points.length >= 2 && pushToUndoStack()) {
        drawn.closed = false;
        updatePolylineBox(drawn);
        annotations.push(claim(drawn));
        setSelectedAnnotation(drawn);
    }
    drawImage();
}

export function initAnnotationInteraction() {
    if (!canvas) {
        console.error('Canvas not initialized. Call initGlobals() first.');
        return;
    }
    enableShiftPan(canvas, viewport, drawImage);
    canvas.addEventListener('mousedown', handleMouseDown);
    // Hover highlighting only wants events actually over the image.
    canvas.addEventListener('mousemove', handleMouseMove);
    canvas.addEventListener('mouseleave', () => {
        setPointer(null);
        setMaskPointer(null);
    });

    // A gesture, once started, belongs to the window. The canvas has floating
    // panels over it and the image can be smaller than the viewport, so a drag
    // regularly passes outside the canvas -- and every event it missed was a
    // frame the rectangle did not grow. Tracked on the canvas alone, a drag
    // that strayed over the 3D panel finished as a zero-sized box, and one
    // released there never finished at all.
    window.addEventListener('mousemove', (event) => {
        if (isDrawing || isDragging || isRotating || box3dDrag || isStroking()) handleMouseMove(event);
    });
    window.addEventListener('mouseup', handleMouseUp);
    canvas.addEventListener('wheel', handleWheel);
    blockContextMenu(canvas.closest('.image-container'));
}
