/** The canvas: the picture and the shapes over it. How each is drawn is in draw/, when in state/redraw.ts. */
import { isBox, isBox3D, isPath, isPoint, isPose } from '../core/annotypes/shapes.js';
import { onPreferencesChange, preferences } from '../core/preferences.js';
import type { Annotation, Point } from '../core/types.js';
import { drawBox3D } from './draw/box3d.js';
import { drawLabel, drawReadingOrder, drawSelectionHandles } from './draw/labels.js';
import { drawPose } from './draw/pose.js';
import { drawLayers, dropSheets, wholeView, type Area, type Layer } from './draw/sheets.js';
import { drawBox, drawPoint, drawPolygon, drawPolyline } from './draw/shapes.js';
import { moveOutlines } from './draw/motion.js';
import { drawPins } from './issuePins.js';
import { styleOf } from './draw/style.js';
import { placesInView } from './placed.js';
import type { Bounds } from './shared/bounds.js';
import { handles, onCameraChange } from '../scene3d/camera.js';
import { annotationsChanged, inView } from './state/image.js';
import { shownOtherView } from './state/otherView.js';
import { drawWith, requestDraw, requestMoving } from './state/redraw.js';
import { selection } from './state/selection.js';
import { work } from './state/task.js';
import { inHand } from './state/tool.js';
import { GRID_SIZE, canvas, clearCanvas, ctx, grid, showAt, toCanvasCoords, viewport } from './state/view.js';
import { isAnnotationVisible } from './state/visible.js';
import { refreshTaskSwitcher } from './taskSwitcher.js';
import { drawMasks } from './tools/labelMapView.js';

let hoveredAnnotation: Annotation | null = null;
/** Where the pointer is over the canvas, for the crosshair; null when it is elsewhere. */
let pointer: Point | null = null;

export function setHoveredAnnotation(annotation: Annotation | null): void {
    if (annotation === hoveredAnnotation) return;
    hoveredAnnotation = annotation;
    // Its label is what shows it, and that is there already when all are.
    if (!preferences.show_labels) requestMoving();
}

export function setPointer(at: Point | null): void {
    pointer = at;
    if (preferences.crosshair) requestMoving();
}

const editListeners: Array<() => void> = [];
/** The changes of the annotations the listeners know of. */
let toldOf = -1;

/** Told on the next frame after annotations changed, a drag's every move included, to keep what is worked out from them in step. */
export function onEdit(listener: () => void): void {
    editListeners.push(listener);
}

function drawImage(at: number, holds: boolean): void {
    if (toldOf !== inView.changes) {
        toldOf = inView.changes;
        refreshTaskSwitcher();
        for (const listener of editListeners) listener();
    }
    const other = shownOtherView();
    if (other) {
        dropSheets();
        other.draw();
        return;
    }
    moveOutlines(at);
    const { picture } = inView;
    if (!picture) {
        dropSheets();
        return;
    }
    clearCanvas();
    const places = placesInView();
    const shown: Placed[] = [];
    inView.annotations.forEach((anno, index) => {
        if (anno.type !== 'classification' && isAnnotationVisible(anno)) shown.push({ anno, place: places[index] });
    });
    const layers = layersOf(picture, shown);
    if (shown.length >= MANY) {
        drawLayers(layers, holds);
        return;
    }
    dropSheets();
    for (const layer of layers) layer.draw(wholeView());
}

/** From so many shapes on, those that hold still are kept drawn: fewer are drawn as fast as a sheet is laid down. */
const MANY = 500;

/** A shape that is not hidden, and where it is. */
interface Placed {
    anno: Annotation;
    place: Bounds | null;
}

/** What the canvas shows, from the picture up to the crosshair. */
function layersOf(picture: HTMLImageElement, shown: readonly Placed[]): Layer[] {
    const [width, height] = [picture.width * viewport.zoom, picture.height * viewport.zoom];
    const still = (draw: Layer['draw']): Layer => ({ moves: false, draw });
    const moving = (draw: Layer['draw']): Layer => ({ moves: true, draw });
    const picked = shown.findIndex(({ anno }) => anno === selection.annotation);
    /** The same drawing of every shape, with the selected one in its place among them. */
    const each = (draw: (shape: Placed, area: Area) => void): Layer[] => {
        const some = (from: number, to: number) => (area: Area): void => {
            for (let index = from; index < to; index++) draw(shown[index], area);
        };
        if (picked < 0) return [still(some(0, shown.length))];
        return [still(some(0, picked)), moving(some(picked, picked + 1)), still(some(picked + 1, shown.length))];
    };
    const layers = [still(() => ctx.drawImage(picture, viewport.x, viewport.y, width, height))];
    if (work.type.paints) layers.push(moving(() => drawMasks(ctx, inHand.tool)));
    layers.push(...each(({ anno, place }, area) => {
        if (reachesArea(anno, place, area)) drawShape(anno);
        drawReadingOrder(anno, area);
    }));
    const { draft } = inHand;
    if (draft) layers.push(moving(() => drawShape(draft)));
    if (grid.shown) layers.push(still(() => drawGrid(picture)));
    const { annotation } = selection;
    if (annotation) layers.push(moving(() => drawSelectionHandles(annotation)));
    const hovered = shown.find(({ anno }) => anno === hoveredAnnotation);
    if (preferences.show_labels) layers.push(...each(({ anno }, area) => drawLabel(anno, area)));
    else if (hovered) layers.push(moving((area) => drawLabel(hovered.anno, area)));
    layers.push(moving(() => {
        drawPins(ctx);
        if (preferences.crosshair && pointer) drawCrosshair(pointer, viewport.x + width, viewport.y + height);
    }));
    return layers;
}

/** How far the light and the handles of the selected shape reach round it on the canvas, at most. */
const LIGHT = 128;
/** The same of any other shape, beside its outline: its joints or its dot. */
const DOT = 8;

/** Whether anything of a shape shows in the area: outside the view none is drawn, and nothing goes on for it. */
function reachesArea(anno: Annotation, place: Bounds | null, area: Area): boolean {
    if (!place) return false;
    const { x, y } = toCanvasCoords(place.x, place.y);
    const [right, bottom] = [x + place.width * viewport.zoom, y + place.height * viewport.zoom];
    const within = (reach: number): boolean =>
        right >= area.left - reach && x <= area.right + reach && bottom >= area.top - reach && y <= area.bottom + reach;
    // Most are far outside: their style need not be worked out.
    if (within(LIGHT)) return anno === selection.annotation || within(DOT + styleOf(anno).strokeWidth);
    // The handles of a 3D box stand off it.
    return anno === selection.annotation && isBox3D(anno) && handles(anno.box3d).some(({ at }) => {
        const handle = toCanvasCoords(at.x, at.y);
        return handle.x >= area.left - DOT && handle.x <= area.right + DOT && handle.y >= area.top - DOT && handle.y <= area.bottom + DOT;
    });
}

/** One shape; a label map and an image's class are not drawn as one. */
function drawShape(anno: Annotation): void {
    if (isBox(anno)) drawBox(anno);
    else if (isPath(anno)) (anno.type === 'polygon' ? drawPolygon : drawPolyline)(anno);
    else if (isPoint(anno)) drawPoint(anno);
    else if (isPose(anno)) drawPose(anno);
    else if (isBox3D(anno)) drawBox3D(anno);
}

function drawGrid(picture: HTMLImageElement): void {
    ctx.save();
    ctx.beginPath();
    ctx.strokeStyle = 'rgba(0, 0, 0, 0.2)';
    for (let x = 0; x < picture.width; x += GRID_SIZE) {
        const canvasX = toCanvasCoords(x, 0).x;
        ctx.moveTo(canvasX, viewport.y);
        ctx.lineTo(canvasX, viewport.y + picture.height * viewport.zoom);
    }
    for (let y = 0; y < picture.height; y += GRID_SIZE) {
        const canvasY = toCanvasCoords(0, y).y;
        ctx.moveTo(viewport.x, canvasY);
        ctx.lineTo(viewport.x + picture.width * viewport.zoom, canvasY);
    }
    ctx.stroke();
    ctx.restore();
}

/** Guide lines through the pointer, across the image, which ends at `right` and `bottom`. */
function drawCrosshair(at: Point, right: number, bottom: number): void {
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

/** The image as the person likes it to open: fitted to the view, or at 100%. */
export function resetView(): void {
    const other = shownOtherView();
    if (other) {
        other.reset();
        return;
    }
    if (!inView.picture) return;
    const zoom = preferences.initial_zoom === 'actual' ? 1 : viewport.fitZoom || viewport.minZoom;
    showAt({
        x: (viewport.width - inView.picture.width * zoom) / 2, y: (viewport.height - inView.picture.height * zoom) / 2, zoom,
    });
}

/** Draw the canvas from now on whenever what it shows changes: the editor's own state (state/redraw.ts), and what is outside it. */
export function initDrawing(): void {
    drawWith(drawImage);
    onPreferencesChange(requestDraw);
    // The 3D boxes are elsewhere on the photograph.
    onCameraChange(annotationsChanged);
    // The labels are written in a font that may come later than the picture.
    document.fonts.addEventListener('loadingdone', requestDraw);
    // The browser may have let go of what was drawn while nobody saw it.
    canvas.addEventListener('contextrestored', requestDraw);
    document.addEventListener('visibilitychange', requestDraw);
}
