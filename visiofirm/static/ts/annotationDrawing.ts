import { 
    ctx, 
    setupType, 
    currentImage,
    viewport, 
    annotations, 
    isAnnotationVisible,
    selectedAnnotation,
    selectedPointIndex,
    gridEnabled,
    gridSize,
    currentAnnotation,
    isDrawing
} from './globals.js';
import { toCanvasCoords } from './annotationCore.js';
import { drawLabelTag, getResolvedAnnotationStyle, type DrawStyle } from './annotationStyles.js';
import { hexToRgb, hexToRgba } from './color.js';
import { preferences } from './preferences.js';
import type { Annotation, Point } from './types.js';
import { EDGES, corners, handles, project } from './camera3d.js';

let hoveredAnnotation: Annotation | null = null;
/** Where the pointer is over the canvas, for the crosshair; null when it is elsewhere. */
let pointer: Point | null = null;
let dashOffset = 0;
let neonOffset = 0;
let lastTimestamp = 0;
let neonPhase = 0;

export function setHoveredAnnotation(annotation: Annotation | null): void {
    hoveredAnnotation = annotation;
}

export function setPointer(at: Point | null): void {
    pointer = at;
}

/** The shape's style now: dimmed when another shape is selected and the person wants that. */
function styleOf(anno: Annotation): DrawStyle {
    return getResolvedAnnotationStyle(anno, {
        selected: anno === selectedAnnotation,
        dimmed: preferences.dim_unselected && selectedAnnotation !== null && anno !== selectedAnnotation,
    });
}

function animateCanvasEffects(timestamp: number): void {
    if (!lastTimestamp) lastTimestamp = timestamp;
    const delta = timestamp - lastTimestamp;
    dashOffset = (dashOffset + delta * 0.05) % 40;
    neonOffset += delta * 0.18;
    neonPhase = (neonPhase + delta * 0.006) % (Math.PI * 2);
    lastTimestamp = timestamp;
    if (!isDrawing) {
        drawImage();
    }
    requestAnimationFrame(animateCanvasEffects);
}

requestAnimationFrame(animateCanvasEffects);

// No teardown handler: the browser cancels pending animation frames when the
// document goes away, and `unload` is blocked by Permissions Policy in current
// Chrome, which logged a violation on every page load.

export function drawImage() {
    if (!currentImage) return;
    ctx.clearRect(0, 0, viewport.width, viewport.height);
    const drawWidth = currentImage.width * viewport.zoom;
    const drawHeight = currentImage.height * viewport.zoom;
    if (drawWidth < viewport.width) {
        viewport.x = (viewport.width - drawWidth) / 2;
    } else {
        viewport.x = Math.max(viewport.width - drawWidth, Math.min(0, viewport.x));
    }
    if (drawHeight < viewport.height) {
        viewport.y = (viewport.height - drawHeight) / 2;
    } else {
        viewport.y = Math.max(viewport.height - drawHeight, Math.min(0, viewport.y));
    }
    ctx.drawImage(currentImage, viewport.x, viewport.y, drawWidth, drawHeight);
    drawAnnotations();
    if (currentAnnotation) {
        if (currentAnnotation.type === 'rect' || currentAnnotation.type === 'obbox') {
            drawRectAnnotation(currentAnnotation);
        } else if (currentAnnotation.type === 'polygon') {
            drawPolygonAnnotation(currentAnnotation);
        }
    }
    if (gridEnabled) {
        ctx.save();
        ctx.beginPath();
        ctx.strokeStyle = 'rgba(0, 0, 0, 0.2)';
        for (let x = 0; x < currentImage.width; x += gridSize) {
            const canvasX = toCanvasCoords(x, 0).x;
            ctx.moveTo(canvasX, viewport.y);
            ctx.lineTo(canvasX, viewport.y + currentImage.height * viewport.zoom);
        }
        for (let y = 0; y < currentImage.height; y += gridSize) {
            const canvasY = toCanvasCoords(0, y).y;
            ctx.moveTo(viewport.x, canvasY);
            ctx.lineTo(viewport.x + currentImage.width * viewport.zoom, canvasY);
        }
        ctx.stroke();
        ctx.restore();
    }
    if (selectedAnnotation) {
        drawSelectionHandles(selectedAnnotation);
    }
    if (preferences.show_labels) {
        annotations.filter(anno => anno.type !== 'classification' && isAnnotationVisible(anno)).forEach(drawLabel);
    } else if (hoveredAnnotation) {
        drawLabel(hoveredAnnotation);
    }
    if (preferences.crosshair && pointer) drawCrosshair(pointer);
}

/** Guide lines through the pointer, across the image. */
function drawCrosshair(at: Point): void {
    const right = viewport.x + currentImage.width * viewport.zoom;
    const bottom = viewport.y + currentImage.height * viewport.zoom;
    if (at.x < viewport.x || at.x > right || at.y < viewport.y || at.y > bottom) return;
    ctx.save();
    ctx.setLineDash([4, 4]);
    ctx.lineWidth = 1;
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.85)';
    ctx.shadowColor = 'rgba(0, 0, 0, 0.6)';
    ctx.shadowBlur = 2;
    ctx.beginPath();
    ctx.moveTo(viewport.x, at.y);
    ctx.lineTo(right, at.y);
    ctx.moveTo(at.x, viewport.y);
    ctx.lineTo(at.x, bottom);
    ctx.stroke();
    ctx.restore();
}

function drawAnnotations() {
    annotations
        .filter(anno => (
            anno.type !== 'classification' && isAnnotationVisible(anno)
        ))
        .forEach(anno => {
            if (anno.type === 'rect' || anno.type === 'obbox') {
                drawRectAnnotation(anno);
            } else if (anno.type === 'polygon') {
                drawPolygonAnnotation(anno);
            } else if (anno.type === 'box3d' && anno.box3d) {
                drawBox3DAnnotation(anno);
            }
        });
}

/**
 * A 3D box on the photograph: its eight corners projected back through the
 * camera that produced the depth map, drawn as a wireframe.
 *
 * The front face is drawn heavier than the back one, which is what makes a
 * flat wireframe read as a solid at a glance. Nothing is drawn until the
 * camera has arrived -- without it there is no way to know where the corners
 * land, and guessing would put the box somewhere confidently wrong.
 */
function drawBox3DAnnotation(anno: Annotation): void {
    const flat = corners(anno.box3d).map(project);
    if (flat.some(point => point === null)) return;

    const style = styleOf(anno);
    const screen = flat.map(point => toCanvasCoords(point.x, point.y));

    ctx.save();
    ctx.setLineDash(style.dash);
    if (anno.isPreannotation) ctx.lineDashOffset = dashOffset;
    ctx.strokeStyle = style.strokeColor;
    ctx.lineJoin = 'round';

    // The back face and the uprights, then the front face over them.
    ctx.lineWidth = Math.max(1, style.strokeWidth * 0.7);
    ctx.globalAlpha = 0.55 * style.alpha;
    ctx.beginPath();
    for (const [from, to] of EDGES.slice(4)) {
        ctx.moveTo(screen[from].x, screen[from].y);
        ctx.lineTo(screen[to].x, screen[to].y);
    }
    ctx.stroke();

    ctx.globalAlpha = style.alpha;
    ctx.lineWidth = style.strokeWidth;
    ctx.beginPath();
    for (const [from, to] of EDGES.slice(0, 4)) {
        ctx.moveTo(screen[from].x, screen[from].y);
        ctx.lineTo(screen[to].x, screen[to].y);
    }
    ctx.stroke();

    if (style.renderMode !== 'outline') fillBox3DFaces(screen, style.fillColor);

    if (anno === selectedAnnotation) drawBox3DHandles(anno, screen, style);
    ctx.restore();
}

/** The six faces, as corner indices into `corners()`: bottom, top, then sides. */
const FACES: ReadonlyArray<readonly number[]> = [
    [0, 1, 2, 3], [4, 5, 6, 7],
    [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7],
];

/**
 * Wash every face in the class's fill colour, under the edges.
 *
 * Each face at a fraction of the fill opacity, so where faces overlap the
 * box reads deeper, the way a tinted glass box would -- one flat hull would
 * look like a 2D patch. The colour already carries the style's opacity.
 */
function fillBox3DFaces(screen: Point[], fillColor: string): void {
    ctx.save();
    ctx.setLineDash([]);
    ctx.globalAlpha *= 0.6;
    ctx.fillStyle = fillColor;
    for (const face of FACES) {
        ctx.beginPath();
        ctx.moveTo(screen[face[0]].x, screen[face[0]].y);
        for (const index of face.slice(1)) ctx.lineTo(screen[index].x, screen[index].y);
        ctx.closePath();
        ctx.fill();
    }
    ctx.restore();
}

/** Radius of a face grab point, and of the corner markers, in canvas pixels. */
const HANDLE_RADIUS = 5.5;
const CORNER_RADIUS = 3;
const HANDLE_FACE_COLOUR = '#2563eb';
const HANDLE_TURN_COLOUR = '#f59e0b';

/**
 * The grab points on a selected box, and the marching outline that says it is
 * selected.
 *
 * Corners are marked but not grabbable: in one view a corner could be moving
 * along any of three axes, so a drag on it has no single meaning. The face
 * handles each move along one axis, and the ring above turns it.
 */
function drawBox3DHandles(anno: Annotation, screen: Point[], style: DrawStyle): void {
    // Marching ants round the near face -- the same animation the predictions
    // use, so "this one is live" reads the same way everywhere.
    ctx.save();
    ctx.setLineDash([6, 4]);
    ctx.lineDashOffset = -dashOffset;
    ctx.strokeStyle = style.strokeColor;
    ctx.lineWidth = Math.max(2, style.strokeWidth);
    ctx.globalAlpha = 0.9;
    ctx.beginPath();
    for (const [from, to] of EDGES.slice(0, 4)) {
        ctx.moveTo(screen[from].x, screen[from].y);
        ctx.lineTo(screen[to].x, screen[to].y);
    }
    ctx.stroke();
    ctx.restore();

    ctx.save();
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;
    ctx.fillStyle = '#ffffff';
    ctx.strokeStyle = style.strokeColor;
    ctx.lineWidth = 1.5;
    for (const corner of screen) {
        ctx.beginPath();
        ctx.arc(corner.x, corner.y, CORNER_RADIUS, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
    }

    for (const handle of handles(anno.box3d)) {
        const at = toCanvasCoords(handle.at.x, handle.at.y);
        ctx.beginPath();
        if (handle.axis === 'yaw') {
            // An open ring, so it does not read as one more face to push.
            ctx.arc(at.x, at.y, HANDLE_RADIUS + 1.5, 0.25 * Math.PI, 1.9 * Math.PI);
            ctx.lineWidth = 2.5;
            ctx.strokeStyle = HANDLE_TURN_COLOUR;
            ctx.stroke();
        } else {
            ctx.arc(at.x, at.y, HANDLE_RADIUS, 0, Math.PI * 2);
            ctx.fillStyle = HANDLE_FACE_COLOUR;
            ctx.fill();
            ctx.lineWidth = 1.5;
            ctx.strokeStyle = '#ffffff';
            ctx.stroke();
        }
    }
    ctx.restore();
}

/** ``hex`` blended ``ratio`` of the way to white. */
function mixWithWhite(hex: string, ratio: number, alpha = 1): string {
    const { r, g, b } = hexToRgb(hex);
    const blend = (value: number) => Math.round(value + (255 - value) * ratio);
    return `rgba(${blend(r)}, ${blend(g)}, ${blend(b)}, ${alpha})`;
}

function clamp(value: number, min: number, max: number): number {
    return Math.min(max, Math.max(min, value));
}

function strokeCurrentPath(style: DrawStyle, { selected = false, perimeter = 0 } = {}): void {
    const baseWidth = style.strokeWidth;
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    ctx.lineWidth = baseWidth;
    ctx.strokeStyle = style.strokeColor;
    ctx.shadowBlur = 0;
    ctx.stroke();

    if (!selected) return;

    const glowStrength = 0.55 + 0.45 * Math.sin(neonPhase);
    const haloColor = hexToRgba(style.strokeColor, 0.3 + glowStrength * 0.2);
    const neonRatio = 0.58 + glowStrength * 0.12;
    const neonColor = mixWithWhite(style.strokeColor, neonRatio);
    const neonCore = mixWithWhite(style.strokeColor, 0.82);

    ctx.save();
    ctx.shadowColor = haloColor;
    ctx.shadowBlur = 10 + glowStrength * 18;
    ctx.lineWidth = baseWidth + 1.5 + glowStrength * 2;
    ctx.strokeStyle = hexToRgba(style.strokeColor, 0.75);
    ctx.stroke();
    ctx.restore();

    if (perimeter <= 0) return;

    const segmentLength = clamp(perimeter * 0.18, 26, 150);
    const gapLength = Math.max(1, perimeter - segmentLength);
    const travelOffset = -(neonOffset % perimeter);
    const oppositeOffset = travelOffset - perimeter / 2;

    [travelOffset, oppositeOffset].forEach(offset => {
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        ctx.setLineDash([segmentLength, gapLength]);
        ctx.lineDashOffset = offset;
        ctx.shadowColor = neonColor;
        ctx.shadowBlur = 24 + glowStrength * 22;
        ctx.lineWidth = baseWidth + 4 + glowStrength * 2;
        ctx.strokeStyle = mixWithWhite(style.strokeColor, neonRatio, 0.98);
        ctx.stroke();
        ctx.restore();

        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        ctx.setLineDash([segmentLength * 0.72, Math.max(1, perimeter - segmentLength * 0.72)]);
        ctx.lineDashOffset = offset - segmentLength * 0.08;
        ctx.shadowColor = neonCore;
        ctx.shadowBlur = 14 + glowStrength * 14;
        ctx.lineWidth = baseWidth + 2 + glowStrength;
        ctx.strokeStyle = neonCore;
        ctx.stroke();
        ctx.restore();

        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        ctx.setLineDash([segmentLength * 0.34, Math.max(1, perimeter - segmentLength * 0.34)]);
        ctx.lineDashOffset = offset - segmentLength * 0.12;
        ctx.shadowColor = 'rgba(255, 255, 255, 1)';
        ctx.shadowBlur = 10 + glowStrength * 10;
        ctx.lineWidth = Math.max(1.5, baseWidth * 0.8 + 0.8);
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.98)';
        ctx.stroke();
        ctx.restore();
    });
}

function drawRectAnnotation(anno: Annotation): void {
    ctx.save();
    const style = styleOf(anno);
    const centerX = anno.x + anno.width / 2;
    const centerY = anno.y + anno.height / 2;
    const canvasCenter = toCanvasCoords(centerX, centerY);
    ctx.translate(canvasCenter.x, canvasCenter.y);
    if (anno.rotation) ctx.rotate(anno.rotation * Math.PI / 180);
    const topLeft = { x: -anno.width * viewport.zoom / 2, y: -anno.height * viewport.zoom / 2 };
    const size = { width: anno.width * viewport.zoom, height: anno.height * viewport.zoom };
    const perimeter = 2 * (size.width + size.height);
    ctx.beginPath();
    ctx.rect(topLeft.x, topLeft.y, size.width, size.height);
    ctx.globalAlpha = style.alpha;
    ctx.setLineDash(style.dash);
    if (anno.isPreannotation) {
        ctx.lineDashOffset = dashOffset;
    }
    if (style.renderMode === 'fill' || style.renderMode === 'outline_fill') {
        ctx.fillStyle = style.fillColor;
        ctx.fill();
    }
    if (style.renderMode === 'outline' || style.renderMode === 'outline_fill') {
        strokeCurrentPath(style, { selected: anno === selectedAnnotation, perimeter });
    }
    ctx.restore();
}

function drawPolygonAnnotation(anno: Annotation): void {
    if (!anno.points || anno.points.length < 1) return;
    ctx.save();
    const style = styleOf(anno);
    ctx.beginPath();
    const firstPoint = toCanvasCoords(anno.points[0].x, anno.points[0].y);
    ctx.moveTo(firstPoint.x, firstPoint.y);
    let perimeter = 0;
    let previousPoint = firstPoint;
    for (let i = 1; i < anno.points.length; i++) {
        const p = toCanvasCoords(anno.points[i].x, anno.points[i].y);
        perimeter += Math.hypot(p.x - previousPoint.x, p.y - previousPoint.y);
        ctx.lineTo(p.x, p.y);
        previousPoint = p;
    }
    if (anno.closed) {
        perimeter += Math.hypot(firstPoint.x - previousPoint.x, firstPoint.y - previousPoint.y);
        ctx.closePath();
    }
    ctx.globalAlpha = style.alpha;
    ctx.setLineDash(style.dash);
    if (anno.isPreannotation) {
        ctx.lineDashOffset = dashOffset;
    }
    if ((style.renderMode === 'fill' || style.renderMode === 'outline_fill') && anno.closed) {
        ctx.fillStyle = style.fillColor;
        ctx.fill();
    }
    if (style.renderMode === 'outline' || style.renderMode === 'outline_fill' || !anno.closed) {
        strokeCurrentPath(style, { selected: anno === selectedAnnotation, perimeter });
    }
    
    // Draw points for in-progress polygon
    if (!anno.closed) {
        anno.points.forEach(point => {
            const p = toCanvasCoords(point.x, point.y);
            ctx.beginPath();
            ctx.arc(p.x, p.y, 3, 0, Math.PI * 2);
            ctx.fillStyle = 'red';
            ctx.fill();
        });
    }
    ctx.restore();
}

/** The shape's top-left corner on screen, where its label goes. */
function labelAnchor(anno: Annotation): Point | null {
    if (anno.type === 'rect' || anno.type === 'obbox') {
        const center = toCanvasCoords(anno.x + anno.width / 2, anno.y + anno.height / 2);
        return { x: center.x - (anno.width * viewport.zoom) / 2, y: center.y - (anno.height * viewport.zoom) / 2 };
    }
    if (anno.type === 'polygon' && anno.points.length) {
        const screen = anno.points.map(point => toCanvasCoords(point.x, point.y));
        return { x: Math.min(...screen.map(p => p.x)), y: Math.min(...screen.map(p => p.y)) };
    }
    if (anno.type === 'box3d' && anno.box3d) {
        // Over the box's highest visible corner, so the label does not sit
        // inside the wireframe.
        const flat = corners(anno.box3d).map(project).filter(Boolean);
        if (!flat.length) return null;
        const screen = flat.map(point => toCanvasCoords(point.x, point.y));
        return screen.reduce((best, point) => (point.y < best.y ? point : best), screen[0]);
    }
    return null;
}

function drawLabel(anno: Annotation): void {
    const at = labelAnchor(anno);
    if (at) drawLabelTag(ctx, anno, at.x, at.y);
}

function drawSelectionHandles(anno: Annotation): void {
    const shakerRadius = preferences.handle_size;
    const selectedHandleRadius = shakerRadius + 10;
    if (anno.type === 'rect' || anno.type === 'obbox') {
        ctx.save();
        const centerX = anno.x + anno.width / 2;
        const centerY = anno.y + anno.height / 2;
        const canvasCenter = toCanvasCoords(centerX, centerY);
        ctx.translate(canvasCenter.x, canvasCenter.y);
        if (anno.rotation) ctx.rotate(anno.rotation * Math.PI / 180);
        const halfWidth = anno.width * viewport.zoom / 2;
        const halfHeight = anno.height * viewport.zoom / 2;
        const handles = [
            { x: -halfWidth, y: -halfHeight },
            { x: halfWidth, y: -halfHeight },
            { x: -halfWidth, y: halfHeight },
            { x: halfWidth, y: halfHeight },
            { x: 0, y: -halfHeight },
            { x: 0, y: halfHeight },
            { x: -halfWidth, y: 0 },
            { x: halfWidth, y: 0 }
        ];
        ctx.fillStyle = 'red';
        handles.forEach((handle, index) => {
            ctx.beginPath();
            ctx.arc(handle.x, handle.y, shakerRadius, 0, Math.PI * 2);
            ctx.fill();
            if (index === selectedPointIndex) {
                ctx.beginPath();
                ctx.arc(handle.x, handle.y, selectedHandleRadius, 0, Math.PI * 2);
                ctx.strokeStyle = 'blue';
                ctx.lineWidth = 3;
                ctx.stroke();
            }
        });
        if (setupType === "Oriented Bounding Box") {
            const rotationHandle = { x: 0, y: -halfHeight - 20 / viewport.zoom };
            ctx.fillStyle = 'blue';
            ctx.beginPath();
            ctx.arc(rotationHandle.x, rotationHandle.y, shakerRadius + 2, 0, Math.PI * 2);
            ctx.fill();
            ctx.strokeStyle = 'white';
            ctx.fillStyle = 'white';
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.arc(rotationHandle.x, rotationHandle.y, 8, -Math.PI / 2, Math.PI / 3);
            ctx.stroke();
            const angle = Math.PI / 3;
            const arrowSize = 5;
            const arrowX = rotationHandle.x + 8 * Math.cos(angle);
            const arrowY = rotationHandle.y + 8 * Math.sin(angle);
            ctx.beginPath();
            ctx.moveTo(arrowX, arrowY);
            ctx.lineTo(arrowX - arrowSize * 0.8, arrowY - arrowSize * 0.6);
            ctx.lineTo(arrowX - arrowSize * 0.3, arrowY - arrowSize * 0.3);
            ctx.lineTo(arrowX + arrowSize * 0.4, arrowY - arrowSize * 1.2);
            ctx.fill();
        }
        ctx.restore();
    } else if (anno.type === 'polygon') {
        ctx.fillStyle = 'red';
        anno.points.forEach((point, index) => {
            const p = toCanvasCoords(point.x, point.y);
            ctx.beginPath();
            ctx.arc(p.x, p.y, shakerRadius, 0, Math.PI * 2);
            ctx.fill();
            if (index === selectedPointIndex) {
                ctx.beginPath();
                ctx.arc(p.x, p.y, selectedHandleRadius, 0, Math.PI * 2);
                ctx.strokeStyle = 'blue';
                ctx.lineWidth = 3;
                ctx.stroke();
            }
        });
    }
}

/** The image as the person likes it to open: fitted to the view, or at 100%. */
export function resetView() {
    viewport.zoom = preferences.initial_zoom === 'actual' ? 1 : viewport.fitZoom || viewport.minZoom;
    viewport.x = (viewport.width - currentImage.width * viewport.zoom) / 2;
    viewport.y = (viewport.height - currentImage.height * viewport.zoom) / 2;
    drawImage();
}
