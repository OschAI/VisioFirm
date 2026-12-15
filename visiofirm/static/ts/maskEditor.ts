/**
 * The Semantic Segmentation editor: a label map painted with a brush, an
 * eraser, a fill bucket, a polygon or one SAM click.
 *
 * The image's annotations stay what every other editor works on -- one mask
 * per class, as RLE -- so undo, Approve, the class panel and the prediction
 * filter work unchanged. The tools paint a label map composed from them, and
 * each finished stroke is turned back into masks: one undo step, one draft
 * save, on release.
 */
import type { Annotation, Mask, Point } from './types.js';
import {
    annotations, classColors, currentImage, currentImageKey, isAnnotationLabelHidden, passesPredictionFilter,
    projectName, selectedClass, setAnnotations, viewport,
} from './globals.js';
import { onHistoryChange, pushToUndoStack, toCanvasCoords } from './annotationCore.js';
import { classColour, RENDER_MODES, type RenderMode } from './annotationStyles.js';
import { hexToRgb } from './color.js';
import { preferences } from './preferences.js';
import { api } from './api.js';
import { byId } from './dom.js';
import { asPercent, bindSlider, setSlider } from './slider.js';
import {
    blankMap, brushLine, encodeAll, floodFill, paintCover, paintMask, union, valuesIn, type LabelMap, type Region,
} from './labelMap.js';

/** The tools that paint the map directly; the polygon and SAM click finish elsewhere. */
const PAINT_TOOLS = ['brush', 'eraser', 'fill'] as const;
type PaintTool = (typeof PAINT_TOOLS)[number];

export function isPaintTool(mode: string): mode is PaintTool {
    return PAINT_TOOLS.some(tool => tool === mode);
}

const settings = {
    /**
     * The brush size, 0 to 1. It grows exponentially, from 1 pixel to a tenth
     * of the image's longer side, so small sizes get fine steps and the
     * largest brush suits the image whatever its resolution.
     */
    size: 0.55,
    onlyUnlabelled: false,
    opacity: 0.35,
    renderMode: 'outline_fill' as RenderMode,
};

/** Class indices of the map: `i + 1` is `labels[i]`. The project's classes, then any other label met. */
const labels: string[] = [];
let human: LabelMap | null = null;
let proposals: LabelMap | null = null;
/** The annotations the maps were composed from, and whether each was a proposal, to notice when undo or Approve replaced them. */
let composed: Array<[Annotation, boolean]> = [];

const overlay = document.createElement('canvas');
let pixels: ImageData | null = null;
/**
 * The selected class's painted pixels -- what the eraser clears; predictions
 * are not erasable -- in white, drawn over the map when it is picked and
 * while erasing. Built only when first shown, then kept up to date with
 * the strokes; `marked` is the class it holds, null when it must be rebuilt.
 */
const highlight = document.createElement('canvas');
let marks: ImageData | null = null;
let marked: string | null = null;
let renderKey = '';
/** The class last picked, and when: picking one makes its pixels pulse for `PULSE_MS`. */
let pulsed: string | null = null;
let pulseFrom = 0;
const PULSE_MS = 900;

let stroke: { tool: PaintTool; last: Point; region: Region | null } | null = null;
let pointer: Point | null = null;
let saving: Promise<void> = Promise.resolve();

/** The brush's radius, in image pixels, for the image being painted. */
function brushRadius(): number {
    const longest = human ? Math.max(human.width, human.height) : 0;
    return Math.max(1, Math.round(Math.max(2, longest / 10) ** settings.size));
}

function indexOf(label: string): number {
    let index = labels.indexOf(label);
    if (index < 0) index = labels.push(label) - 1;
    return index + 1;
}

/** Compose the maps again if the annotations changed under them: undo, Approve, another image. */
function sync(): void {
    if (!currentImage) return;
    const { width, height } = currentImage;
    const same = human && human.width === width && human.height === height
        && composed.length === annotations.length
        && annotations.every((a, i) => a === composed[i][0] && a.isPreannotation === composed[i][1]);
    if (same) return;
    if (!labels.length) labels.push(...Object.keys(classColors));
    human = blankMap(width, height);
    proposals = blankMap(width, height);
    for (const annotation of annotations) {
        if (annotation.mask && !annotation.isPreannotation) paintMask(human, annotation.mask, indexOf(annotation.label), true);
    }
    // The surest proposal first, as the server shows them.
    const shown = annotations.filter(a => a.mask && a.isPreannotation && passesPredictionFilter(a))
        .sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0));
    for (const annotation of shown) paintMask(proposals, annotation.mask, indexOf(annotation.label), true);
    remember();
    renderKey = '';
}

function remember(): void {
    composed = annotations.map(a => [a, a.isPreannotation]);
}

/** What the overlay's colours depend on, besides the maps. */
function currentRenderKey(): string {
    const hidden = labels.filter(isAnnotationLabelHidden).join('\u0001');
    return [settings.opacity, settings.renderMode, preferences.annotation_opacity, preferences.prediction_opacity,
            hidden, labels.length].join('|');
}

/**
 * Colour `region` of the overlay from the maps: fill and outline by the
 * render mode, proposals fainter, hidden classes not at all.
 */
function render(region: Region | null): void {
    if (!human || !proposals) return;
    const { width, height } = human;
    if (!pixels || pixels.width !== width || pixels.height !== height) {
        overlay.width = width;
        overlay.height = height;
        pixels = new ImageData(width, height);
        region = null;
    }
    const area = region
        ? { x0: Math.max(0, region.x0 - 1), y0: Math.max(0, region.y0 - 1),
            x1: Math.min(width, region.x1 + 1), y1: Math.min(height, region.y1 + 1) }
        : { x0: 0, y0: 0, x1: width, y1: height };
    const colours = labels.map(label => (isAnnotationLabelHidden(label) ? null : hexToRgb(classColour(label))));
    const fill = settings.renderMode !== 'outline';
    const outline = settings.renderMode !== 'fill';
    // At full opacity a painted area hides the image; at zero it is invisible.
    const people = settings.opacity * preferences.annotation_opacity * 255;
    const models = settings.opacity * preferences.prediction_opacity * 0.6 * 255;
    const out = pixels.data;
    for (let y = area.y0; y < area.y1; y++) {
        for (let x = area.x0; x < area.x1; x++) {
            const at = y * width + x;
            const own = human.data[at];
            const map = own ? human : proposals;
            const value = own || proposals.data[at];
            const colour = value ? colours[value - 1] : null;
            const o = at * 4;
            if (!colour) {
                out[o + 3] = 0;
                continue;
            }
            const strength = own ? people : models;
            out[o] = colour.r;
            out[o + 1] = colour.g;
            out[o + 2] = colour.b;
            out[o + 3] = outline && onBorder(map, at, x, y) ? Math.min(255, strength * 1.5) : fill ? strength : 0;
        }
    }
    overlay.getContext('2d').putImageData(pixels, 0, 0, area.x0, area.y0, area.x1 - area.x0, area.y1 - area.y0);
    if (!region) marked = null;
    else if (marked) mark(area);
}

/** Whether the pixel at `at` (`x`, `y`) touches one of another class in `map`. */
function onBorder(map: LabelMap, at: number, x: number, y: number): boolean {
    const value = map.data[at];
    const { width, height, data } = map;
    return (x > 0 && data[at - 1] !== value) || (x < width - 1 && data[at + 1] !== value)
        || (y > 0 && data[at - width] !== value) || (y < height - 1 && data[at + width] !== value);
}

/** Draw the `marked` class's painted pixels into the highlight over `area`, or over the whole image. */
function mark(area: Region | null): void {
    if (!human || !marked) return;
    const { width, height } = human;
    if (!marks || marks.width !== width || marks.height !== height) {
        highlight.width = width;
        highlight.height = height;
        marks = new ImageData(width, height);
        marks.data.fill(255);
        area = null;
    }
    const box = area ?? { x0: 0, y0: 0, x1: width, y1: height };
    const chosen = labels.indexOf(marked) + 1;
    const alpha = marks.data;
    for (let y = box.y0; y < box.y1; y++) {
        for (let x = box.x0; x < box.x1; x++) {
            const at = y * width + x;
            alpha[at * 4 + 3] = human.data[at] !== chosen ? 0 : onBorder(human, at, x, y) ? 255 : 90;
        }
    }
    highlight.getContext('2d').putImageData(marks, 0, 0, box.x0, box.y0, box.x1 - box.x0, box.y1 - box.y0);
}

/**
 * How strongly to show the selected class: a few pulses once it is picked,
 * then steady while the eraser, which erases only that class, is in hand.
 */
function highlightStrength(mode: string, now: number): number {
    const since = now - pulseFrom;
    if (since < PULSE_MS) return 0.85 * Math.abs(Math.sin((since / PULSE_MS) * Math.PI * 2));
    return mode === 'eraser' ? 0.55 : 0;
}

/** Draw the label map under the shapes, and the brush where the pointer is. */
export function drawMasks(context: CanvasRenderingContext2D, mode: string): void {
    sync();
    if (!human || !currentImage) return;
    const now = performance.now();
    if (selectedClass !== pulsed) {
        pulsed = selectedClass;
        pulseFrom = now;
    }
    const key = currentRenderKey();
    if (key !== renderKey) {
        renderKey = key;
        render(null);
    }
    context.save();
    context.imageSmoothingEnabled = false;
    const width = currentImage.width * viewport.zoom;
    const height = currentImage.height * viewport.zoom;
    context.drawImage(overlay, viewport.x, viewport.y, width, height);
    const strength = selectedClass && !isAnnotationLabelHidden(selectedClass) ? highlightStrength(mode, now) : 0;
    if (strength > 0) {
        if (marked !== selectedClass) {
            marked = selectedClass;
            mark(null);
        }
        context.globalAlpha = strength;
        context.drawImage(highlight, viewport.x, viewport.y, width, height);
    }
    context.restore();
    if (pointer && (mode === 'brush' || mode === 'eraser')) {
        const at = toCanvasCoords(pointer.x, pointer.y);
        context.save();
        context.beginPath();
        context.arc(at.x, at.y, brushRadius() * viewport.zoom, 0, Math.PI * 2);
        context.lineWidth = 1.5;
        context.strokeStyle = mode === 'eraser' && !selectedClass ? '#ffffff' : classColour(selectedClass ?? '');
        context.setLineDash(mode === 'eraser' ? [4, 3] : []);
        context.stroke();
        context.restore();
    }
}

/** Where the brush is, in image pixels; null once the pointer has left. */
export function setMaskPointer(at: Point | null): void {
    pointer = at;
}

function activeValue(tool: PaintTool): number | null {
    if (tool === 'eraser') return 0;
    return selectedClass ? indexOf(selectedClass) : null;
}

/**
 * The only class a stroke may paint over, or null for any: the eraser takes
 * off only the selected class, so masks that touch or overlap it stay; the
 * brush, with "Unlabelled only", paints only unlabelled pixels.
 */
function paintsOver(tool: PaintTool): number | null {
    if (tool === 'eraser') return selectedClass ? indexOf(selectedClass) : null;
    return settings.onlyUnlabelled ? 0 : null;
}

/** Begin a stroke, or fill at `at`. False when there is nothing to paint with. */
export function startStroke(tool: PaintTool, at: Point): boolean {
    sync();
    const value = activeValue(tool);
    if (!human || value === null) return false;
    pushToUndoStack();
    if (tool === 'fill') {
        const changed = floodFill(human, at.x, at.y, value, settings.onlyUnlabelled);
        if (changed) finish(changed);
        return true;
    }
    const region = brushLine(human, at, at, brushRadius(), value, paintsOver(tool));
    stroke = { tool, last: at, region };
    render(region);
    return true;
}

export function isStroking(): boolean {
    return stroke !== null;
}

export function continueStroke(at: Point): void {
    if (!stroke || !human) return;
    const value = activeValue(stroke.tool);
    if (value === null) return;
    const region = brushLine(human, stroke.last, at, brushRadius(), value, paintsOver(stroke.tool));
    render(region);
    stroke.region = union(stroke.region, region);
    stroke.last = at;
}

/** Release: the stroke becomes the image's masks, saved once. */
export function endStroke(): void {
    if (!stroke) return;
    const { region } = stroke;
    stroke = null;
    finish(region, false);
}

/** Fill a closed polygon (image pixels) with the active class. */
export function paintPolygon(points: Point[]): void {
    sync();
    if (!human || !currentImage || points.length < 3 || !selectedClass) return;
    const raster = document.createElement('canvas');
    raster.width = human.width;
    raster.height = human.height;
    const context = raster.getContext('2d');
    context.beginPath();
    points.forEach((p, i) => (i ? context.lineTo(p.x, p.y) : context.moveTo(p.x, p.y)));
    context.closePath();
    context.fill();
    const cover = context.getImageData(0, 0, raster.width, raster.height).data;
    pushToUndoStack();
    const changed = paintCover(human, cover, indexOf(selectedClass), settings.onlyUnlabelled);
    if (changed) finish(changed);
}

/** Fill what one SAM click found with the active class. */
export function paintSegment(mask: Mask): void {
    sync();
    if (!human || !selectedClass) return;
    pushToUndoStack();
    const changed = paintMask(human, mask, indexOf(selectedClass), settings.onlyUnlabelled);
    if (changed) finish(changed);
}

/**
 * The map is now the annotator's masks; the proposals stay as they were. Only
 * the classes `changed` reaches are encoded again: those painted there, and
 * those whose box crosses it.
 */
function finish(changed: Region, draw = true): void {
    if (!human) return;
    if (draw) render(changed);
    const crosses = (a: Annotation): boolean =>
        a.x < changed.x1 && a.x + a.width > changed.x0 && a.y < changed.y1 && a.y + a.height > changed.y0;
    const before = annotations.filter(a => a.mask && !a.isPreannotation);
    const touched = valuesIn(human, changed);
    for (const a of before) if (crosses(a)) touched.add(indexOf(a.label));
    touched.delete(0);
    let from = changed.x0;
    let to = changed.x1;
    const kept: Annotation[] = [];
    for (const a of before) {
        if (!touched.has(indexOf(a.label))) {
            kept.push(a);
            continue;
        }
        from = Math.min(from, a.x);
        to = Math.max(to, a.x + a.width);
    }
    const encoded: Annotation[] = encodeAll(human, touched, from, to).map(found => ({
        type: 'mask', label: labels[found.value - 1], rotation: 0, isPreannotation: false,
        mask: found.mask, x: found.x, y: found.y, width: found.width, height: found.height,
    }));
    const masks = [...kept, ...encoded].sort((a, b) => indexOf(a.label) - indexOf(b.label));
    setAnnotations([...masks, ...annotations.filter(a => a.isPreannotation)]);
    remember();
    saveDraft();
}

/** Save the image's masks as a draft, one save at a time and in order. */
function saveDraft(): void {
    const filename = decodeURIComponent((currentImageKey ?? '').split('/').pop() ?? '');
    if (!filename) return;
    const snapshot = annotations.map(a => ({ ...a }));
    saving = saving.then(() => api.images.saveAnnotations(projectName, filename, snapshot, { draft: true }))
        .then((): void => undefined, (error: Error): void => console.error('Could not save the label map:', error));
}

/** Grow or shrink the brush by `step` of its 0 to 1 size: `[` and `]` take 0.05, a Ctrl+scroll notch 0.02. */
export function resizeBrush(step: number): void {
    settings.size = Math.max(0, Math.min(1, settings.size + step));
    const size = byId<HTMLInputElement>('mask-size');
    if (size) setSlider(size, settings.size);
}

/** Bind the mask strip's controls, and save the draft again after an undo. */
export function initMaskEditor(): void {
    const size = byId<HTMLInputElement>('mask-size');
    bindSlider(size, byId('mask-size-value'), asPercent);
    size.addEventListener('input', () => { settings.size = Number(size.value); });
    const only = byId<HTMLInputElement>('mask-only-unlabelled');
    only.addEventListener('change', () => { settings.onlyUnlabelled = only.checked; });
    const opacity = byId<HTMLInputElement>('mask-opacity');
    bindSlider(opacity, byId('mask-opacity-value'), asPercent);
    opacity.addEventListener('input', () => { settings.opacity = Number(opacity.value); });
    const renderMode = byId<HTMLSelectElement>('mask-render');
    renderMode.addEventListener('change', () => {
        const chosen = RENDER_MODES.find(m => m === renderMode.value);
        if (chosen) settings.renderMode = chosen;
    });
    // Let go of the control once it is set, so B, E, F and [ ] reach the editor again.
    for (const control of [size, only, opacity, renderMode]) {
        control.addEventListener('change', () => control.blur());
    }
    onHistoryChange(saveDraft);
}
