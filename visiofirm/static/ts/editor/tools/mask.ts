/**
 * The Semantic Segmentation tools: a label map painted with a brush, an
 * eraser, a fill bucket, a polygon or one SAM click.
 *
 * Each finished stroke is turned back into the image's masks, one per class:
 * one undo step, one draft save, on release. What the canvas shows of the map
 * is labelMapView.ts; the brush's size and the rest of the strip are in
 * maskSettings.ts.
 */
import { RENDER_MODES } from '../../core/annotypes/styles.js';
import { isMask, type MaskShape } from '../../core/annotypes/shapes.js';
import { byId, requireId } from '../../core/dom.js';
import { did } from '../../core/tourHooks.js';
import type { Annotation, Mask, Point } from '../../core/types.js';
import { asPercent, bindSlider, setSlider } from '../../ui/slider.js';
import { onHistoryChange, pushToUndoStack } from '../annotations.js';
import { clampToImageBounds } from '../geometry.js';
import { inView, setAnnotations } from '../state/image.js';
import { claim } from '../state/task.js';
import { selection } from '../state/selection.js';
import { isFinished, saveDraft } from '../tabs.js';
import type { Gesture, Press } from '../shared/gesture.js';
import { boxOf, brushLine, clip, encodeAll, floodFill, paintCover, paintMask, union, valuesIn, type LabelMap, type Region } from './labelMap.js';
import { holdMap, indexOf, labelOf, mapToPaint, releaseMap, rememberComposed, renderMap } from './labelMapView.js';
import { brushRadius, changeSettings, settings } from './maskSettings.js';

/** The tools that paint the map directly; the polygon and SAM click finish elsewhere. */
type PaintTool = 'brush' | 'eraser' | 'fill';

function activeValue(tool: PaintTool): number | null {
    if (tool === 'eraser') return 0;
    return selection.className ? indexOf(selection.className) : null;
}

/**
 * The only class a stroke may paint over, or null for any: the eraser takes
 * off only the selected class, so masks that touch or overlap it stay; the
 * brush, with "Unpainted only", paints only unlabelled pixels.
 */
function paintsOver(tool: PaintTool): number | null {
    if (tool === 'eraser') return selection.className ? indexOf(selection.className) : null;
    return settings.onlyUnlabelled ? 0 : null;
}

/** One step of a stroke, to paint again if masks that came meanwhile lie over it. */
interface Dab {
    from: Point;
    to: Point;
    radius: number;
    over: number | null;
}

/** Paint with the pointer from `from` until its release. */
function stroking(tool: PaintTool, value: number, from: Point): Gesture {
    const dabs: Dab[] = [];
    let last = from;
    let painted: Region | null = null;
    const paint = (map: LabelMap, dab: Dab): void => {
        const region = brushLine(map, dab.from, dab.to, dab.radius, value, dab.over);
        renderMap(region);
        painted = union(painted, region);
    };
    const paintTo = (to: Point): void => {
        const map = mapToPaint();
        if (!map) return;
        const dab = { from: last, to, radius: brushRadius(map), over: paintsOver(tool) };
        dabs.push(dab);
        paint(map, dab);
        last = to;
    };
    holdMap();
    paintTo(from);
    return {
        move(at) {
            paintTo(clampToImageBounds(at.image));
        },
        end() {
            const now = releaseMap();
            if (!now) return;
            if (now.wiped) for (const dab of dabs) paint(now.map, dab);
            if (painted) finish(now.map, painted, false);
        },
    };
}

/** Begin a stroke, or fill, where the press is; nothing to paint with, or not to be painted, and nothing happens. */
export const pressPaint = (tool: PaintTool): Press => (press) => {
    const at = clampToImageBounds(press.image);
    const map = mapToPaint();
    const value = activeValue(tool);
    if (!map || value === null || !pushToUndoStack()) return null;
    if (tool !== 'fill') return stroking(tool, value, at);
    const changed = floodFill(map, at.x, at.y, value, settings.onlyUnlabelled);
    if (changed) finish(map, changed);
    return null;
};

/** Which pixels of `within` a closed polygon covers, as the canvas fills it. */
function coverOf(points: readonly Point[], { x0, y0, x1, y1 }: Region): Uint8ClampedArray | null {
    if (x1 <= x0 || y1 <= y0) return null;
    const raster = document.createElement('canvas');
    raster.width = x1 - x0;
    raster.height = y1 - y0;
    const context = raster.getContext('2d');
    if (!context) return null;
    context.translate(-x0, -y0);
    context.beginPath();
    points.forEach((p, i) => (i ? context.lineTo(p.x, p.y) : context.moveTo(p.x, p.y)));
    context.closePath();
    context.fill();
    return context.getImageData(0, 0, raster.width, raster.height).data;
}

/** Fill a closed polygon (image pixels) with the active class. */
export function paintPolygon(points: Point[]): void {
    const map = mapToPaint();
    if (!map || points.length < 3 || !selection.className) return;
    const [across, down] = [points.map((p) => p.x), points.map((p) => p.y)];
    const box = clip(map, { x0: Math.min(...across), y0: Math.min(...down), x1: Math.max(...across), y1: Math.max(...down) });
    const cover = coverOf(points, box);
    if (!cover || !pushToUndoStack()) return;
    const changed = paintCover(map, cover, box, indexOf(selection.className), settings.onlyUnlabelled);
    if (changed) finish(map, changed);
}

/** Fill what one SAM click found with the class it was clicked for. */
export function paintSegment(mask: Mask, label: string): void {
    const map = mapToPaint();
    if (!map || !label || !pushToUndoStack()) return;
    const changed = paintMask(map, mask, indexOf(label), settings.onlyUnlabelled);
    if (changed) finish(map, changed);
}

/**
 * The map is now the annotator's masks; the proposals stay as they were. Only
 * the classes `changed` reaches are encoded again: those painted there, and
 * those whose box crosses it.
 */
function finish(map: LabelMap, changed: Region, draw = true): void {
    if (draw) renderMap(changed);
    const crosses = (a: MaskShape): boolean =>
        a.x < changed.x1 && a.x + a.width > changed.x0 && a.y < changed.y1 && a.y + a.height > changed.y0;
    const before = inView.annotations.filter(isMask).filter((a) => !a.isPreannotation);
    const touched = valuesIn(map, changed);
    for (const a of before) if (crosses(a)) touched.add(indexOf(a.label));
    touched.delete(0);
    const again = before.filter((a) => touched.has(indexOf(a.label)));
    const kept = before.filter((a) => !again.includes(a));
    const within = clip(map, again.map(boxOf).reduce(union, changed));
    const encoded: Annotation[] = encodeAll(map, touched, within).map((found) => claim({
        type: 'mask', label: labelOf(found.value), rotation: 0, isPreannotation: false,
        mask: found.mask, x: found.x, y: found.y, width: found.width, height: found.height,
    }));
    const masks = [...kept, ...encoded].sort((a, b) => indexOf(a.label) - indexOf(b.label));
    setAnnotations([...masks, ...inView.annotations.filter((a) => a.isPreannotation)]);
    rememberComposed();
    keepMap();
    did('drawn');
}

/** Each stroke is saved, but on a finished image: that is saved when the person says so. */
function keepMap(): void {
    if (!isFinished()) void saveDraft('Draft, label map');
}

/** Grow or shrink the brush by `step` of its 0 to 1 size: `[` and `]` take 0.05, a Ctrl+scroll notch 0.02. */
export function resizeBrush(step: number): void {
    changeSettings({ size: Math.max(0, Math.min(1, settings.size + step)) });
    const size = byId<HTMLInputElement>('mask-size');
    if (size) setSlider(size, settings.size);
}

/** Bind the mask strip's controls, and save the draft again after an undo. */
export function initMaskEditor(): void {
    const size = requireId<HTMLInputElement>('mask-size');
    bindSlider(size, requireId('mask-size-value'), asPercent);
    size.addEventListener('input', () => changeSettings({ size: Number(size.value) }));
    const only = requireId<HTMLInputElement>('mask-only-unlabelled');
    only.addEventListener('change', () => changeSettings({ onlyUnlabelled: only.checked }));
    const opacity = requireId<HTMLInputElement>('mask-opacity');
    bindSlider(opacity, requireId('mask-opacity-value'), asPercent);
    opacity.addEventListener('input', () => changeSettings({ opacity: Number(opacity.value) }));
    const renderMode = requireId<HTMLSelectElement>('mask-render');
    renderMode.addEventListener('change', () => {
        changeSettings({ renderMode: RENDER_MODES.find((mode) => mode === renderMode.value) ?? settings.renderMode });
    });
    // Let go of the control once it is set, so B, E, F and [ ] reach the editor again
    // (for the select, what has focus is its button, not the select).
    for (const control of [size, only, opacity, renderMode]) {
        control.addEventListener('change', () => {
            if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
        });
    }
    onHistoryChange(keepMap);
}
