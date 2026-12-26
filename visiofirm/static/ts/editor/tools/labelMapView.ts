/**
 * The label map of a Semantic Segmentation image as the canvas shows it.
 *
 * The image's annotations stay what every other editor works on -- one mask
 * per class, as RLE. This composes them into a map of one class per pixel,
 * again whenever something else changed them (undo, Approve, another image),
 * and colours it. The tools of mask.ts paint the map.
 */
import { classColour } from '../../core/annotypes/styles.js';
import { isMask, type MaskShape } from '../../core/annotypes/shapes.js';
import { hexToRgb } from '../../core/colour.js';
import { preferences } from '../../core/preferences.js';
import type { Point } from '../../core/types.js';
import { inView } from '../state/image.js';
import { requestDraw, requestMoving } from '../state/redraw.js';
import { selection } from '../state/selection.js';
import { work } from '../state/task.js';
import { inHand } from '../state/tool.js';
import { toCanvasCoords, viewport } from '../state/view.js';
import { isClassHidden, passesPredictionFilter } from '../state/visible.js';
import { goesOn, standsStill } from '../draw/motion.js';
import { blankMap, boxOf, clearMap, clip, paintMask, sameMask, union, whole, type LabelMap, type Region } from './labelMap.js';
import { MaskLayer } from './maskLayer.js';
import { brushRadius, settings } from './maskSettings.js';

/** Class indices of the map: `i + 1` is `labels[i]`. The project's classes, then any other label met. */
const labels: string[] = [];
/** The maps of one image: what people painted, and what models proposed. */
interface Maps {
    human: LabelMap;
    proposals: LabelMap;
}
let maps: Maps | null = null;
/** What a mask said when the maps were composed: Approve changes the flag of the mask itself, so that would not tell. */
type Composed = Pick<MaskShape, 'mask' | 'label' | 'isPreannotation' | 'x' | 'y' | 'width' | 'height'>;
/** The masks the maps were composed from, in that order, to notice what undo, Approve or the filter changed. */
let composed: Composed[] = [];

const overlay = new MaskLayer();
/**
 * The selected class's painted pixels -- what the eraser clears; predictions
 * are not erasable -- in white, drawn over the map when it is picked and
 * while erasing. Built only when first shown, then kept up to date with the
 * strokes; `marked` is the class it holds and where, null while it is blank.
 */
const highlight = new MaskLayer();
let marked: { label: string; area: Region | null } | null = null;
/** Where the map was painted since it was composed: the masks in view say nothing of it yet. */
let stroke: Region | null = null;
/** Whether a stroke goes on: masks that come meanwhile would wipe what it has painted where they lie, so they wait for its end. */
let held = false;
let renderKey = '';
/** The class last picked, and when: picking one makes its pixels pulse for `PULSE_MS`. */
let pulsed: string | null = null;
let pulseFrom = 0;
const PULSE_MS = 900;
let pointer: Point | null = null;

export function indexOf(label: string): number {
    let index = labels.indexOf(label);
    if (index < 0) index = labels.push(label) - 1;
    return index + 1;
}

/** The class of a value of the map. */
export const labelOf = (value: number): string => labels[value - 1];

/** The masks that show, each before those it lies over: what people painted, then the surest proposal, as the server shows them. */
function shownMasks(): Composed[] {
    const masks = inView.annotations.filter(isMask);
    return [...masks.filter((a) => !a.isPreannotation),
            ...masks.filter((a) => a.isPreannotation && passesPredictionFilter(a)).sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0))]
        .map(({ mask, label, isPreannotation, x, y, width, height }) => ({ mask, label, isPreannotation, x, y, width, height }));
}

/** Whether both paint the same: undo puts copies in place. */
const paintsAlike = (one: Composed, other: Composed): boolean =>
    one.label === other.label && one.isPreannotation === other.isPreannotation && sameMask(one.mask, other.mask);

/** The masks, of those shown now and those composed, that may make the maps look different: come, gone, or under another than before. */
function changedMasks(shown: readonly Composed[]): Composed[] {
    let last = -1;
    const come = shown.filter((mask) => {
        const at = composed.findIndex((old) => paintsAlike(mask, old));
        const moved = at < last;
        last = Math.max(last, at);
        return at < 0 || moved;
    });
    return [...come, ...composed.filter((old) => !shown.some((mask) => paintsAlike(mask, old)))];
}

/** The maps of the image in view, brought up to date where its masks changed under them; null without a picture. */
function currentMaps(): Maps | null {
    if (!inView.picture) return null;
    const { width, height } = inView.picture;
    const shown = shownMasks();
    if (!labels.length) labels.push(...Object.keys(work.colours));
    if (maps?.human.width !== width || maps.human.height !== height) {
        maps = { human: blankMap(width, height), proposals: blankMap(width, height) };
        compose(maps, shown, whole(maps.human));
        renderKey = '';
    } else if (held) {
        return maps;
    } else if (shown.length !== composed.length || shown.some((mask, i) => !paintsAlike(mask, composed[i]))) {
        const changed = changedMasks(shown).map(boxOf).reduce(union, stroke);
        if (changed) {
            compose(maps, shown, clip(maps.human, changed));
            colourMap(clip(maps.human, changed));
        }
    }
    composed = shown;
    return maps;
}

function compose({ human, proposals }: Maps, shown: readonly Composed[], area: Region): void {
    clearMap(human, area);
    clearMap(proposals, area);
    for (const { mask, label, isPreannotation } of shown) paintMask(isPreannotation ? proposals : human, mask, indexOf(label), true, area);
    stroke = null;
}

/** The map the tools paint, of the image in view; null without a picture. */
export const mapToPaint = (): LabelMap | null => currentMaps()?.human ?? null;

/** The mask that shows at a point of the image, in a task of label maps; null for none, and for one of a hidden class. */
export function maskAt({ x, y }: Point): MaskShape | null {
    const current = work.type.shape === 'mask' ? currentMaps() : null;
    if (!current) return null;
    const { human, proposals } = current;
    const [column, row] = [Math.floor(x), Math.floor(y)];
    if (column < 0 || row < 0 || column >= human.width || row >= human.height) return null;
    const at = row * human.width + column;
    const value = human.data[at] || proposals.data[at];
    if (!value || isClassHidden(labelOf(value))) return null;
    return inView.annotations.filter(isMask).find((mask) =>
        mask.label === labelOf(value) && Boolean(mask.isPreannotation) === !human.data[at]) ?? null;
}

/** A stroke begins: the map takes nothing but its paint until `releaseMap`. */
export function holdMap(): void {
    held = true;
}

/**
 * The stroke has ended: the map with the masks that came meanwhile, null
 * without a picture. `wiped` says that they lie over the stroke by now.
 */
export function releaseMap(): { map: LabelMap; wiped: boolean } | null {
    held = false;
    const map = mapToPaint();
    return map && { map, wiped: !stroke };
}

/** The map is what the annotations in view say: a stroke has just been turned into them. */
export function rememberComposed(): void {
    composed = shownMasks();
    stroke = null;
}

/** What the overlay's colours depend on, besides the maps. */
function currentRenderKey(): string {
    const hidden = labels.filter(isClassHidden).join('\u0001');
    return [settings.opacity, settings.renderMode, preferences.annotation_opacity, preferences.prediction_opacity,
            hidden, labels.length].join('|');
}

/** `region` with the pixels beside it, whose borders it may change. */
const around = ({ x0, y0, x1, y1 }: Region, map: LabelMap): Region => clip(map, { x0: x0 - 1, y0: y0 - 1, x1: x1 + 1, y1: y1 + 1 });

/** A tool painted `region` of the map: show it. */
export function renderMap(region: Region): void {
    stroke = union(stroke, region);
    colourMap(region);
    requestDraw();
}

/**
 * Colour `region` of the overlay from the maps, or all that is painted: fill and outline
 * by the render mode, proposals fainter, hidden classes not at all.
 */
function colourMap(region: Region | null): void {
    if (!maps) return;
    const { human, proposals } = maps;
    const { width, height } = human;
    const painted = overlay.size(width, height) && region ? region : composed.map(boxOf).reduce(union, stroke);
    if (!painted) return;
    const area = around(painted, human);
    const colours = labels.map((label) => (isClassHidden(label) ? null : hexToRgb(classColour(label))));
    const fill = settings.renderMode !== 'outline';
    const outline = settings.renderMode !== 'fill';
    // At full opacity a painted area hides the image; at zero it is invisible.
    const people = settings.opacity * preferences.annotation_opacity * 255;
    const models = settings.opacity * preferences.prediction_opacity * 0.6 * 255;
    overlay.paint(area, (out, from, y, x0, x1) => {
        for (let x = x0, o = from; x < x1; x++, o += 4) {
            const at = y * width + x;
            const own = human.data[at];
            const value = own || proposals.data[at];
            const colour = value ? colours[value - 1] : null;
            if (!colour) continue;
            const strength = own ? people : models;
            out[o] = colour.r;
            out[o + 1] = colour.g;
            out[o + 2] = colour.b;
            out[o + 3] = outline && onBorder(own ? human : proposals, at, x, y) ? Math.min(255, strength * 1.5) : fill ? strength : 0;
        }
    });
    // How the map is coloured is nothing to the highlight.
    if (region && marked) mark(human, marked.label, area);
}

/** Whether the pixel at `at` (`x`, `y`) touches one of another class in `map`. */
function onBorder(map: LabelMap, at: number, x: number, y: number): boolean {
    const value = map.data[at];
    const { width, height, data } = map;
    return (x > 0 && data[at - 1] !== value) || (x < width - 1 && data[at + 1] !== value)
        || (y > 0 && data[at - width] !== value) || (y < height - 1 && data[at + width] !== value);
}

/** Draw a class's painted pixels into the highlight, over `area`. */
function mark(human: LabelMap, label: string, area: Region): void {
    const wanted = indexOf(label);
    highlight.paint(area, (out, from, y, x0, x1) => {
        for (let x = x0, o = from; x < x1; x++, o += 4) {
            const at = y * human.width + x;
            if (human.data[at] !== wanted) continue;
            out.fill(255, o, o + 3);
            out[o + 3] = onBorder(human, at, x, y) ? 255 : 90;
        }
    });
    marked = { label, area: union(marked?.area ?? null, area) };
}

/** Have the highlight hold this class's pixels: drawn where they are, and where those of the class before were. */
function markClass(human: LabelMap, label: string): void {
    if (!highlight.size(human.width, human.height)) marked = null;
    if (marked?.label === label) return;
    const before = marked?.area;
    marked = { label, area: null };
    if (before) mark(human, label, before);
    // What it cleared is no part of what it holds now.
    marked.area = null;
    if (stroke) mark(human, label, stroke);
    for (const own of composed) if (!own.isPreannotation && own.label === label) mark(human, label, clip(human, boxOf(own)));
}

/**
 * How strongly to show the selected class: a few pulses once it is picked,
 * then steady while the eraser, which erases only that class, is in hand.
 */
function highlightStrength(tool: string, now: number): number {
    const since = now - pulseFrom;
    if (since < PULSE_MS && !standsStill()) {
        goesOn();
        return 0.85 * Math.abs(Math.sin((since / PULSE_MS) * Math.PI * 2));
    }
    return tool === 'eraser' || since < PULSE_MS ? 0.55 : 0;
}

/** Draw the label map under the shapes, and the brush where the pointer is. */
export function drawMasks(context: CanvasRenderingContext2D, tool: string): void {
    const current = currentMaps();
    if (!current) return;
    const { human } = current;
    const now = performance.now();
    const label = selection.className;
    if (label !== pulsed) {
        pulsed = label;
        pulseFrom = now;
        // Shown without pulsing, it has to be taken away again.
        if (standsStill()) window.setTimeout(requestDraw, PULSE_MS);
    }
    const key = currentRenderKey();
    if (key !== renderKey) {
        renderKey = key;
        colourMap(null);
    }
    context.save();
    context.imageSmoothingEnabled = false;
    const [width, height] = [human.width * viewport.zoom, human.height * viewport.zoom];
    overlay.draw(context, width, height);
    const strength = label && !isClassHidden(label) ? highlightStrength(tool, now) : 0;
    if (label && strength > 0) {
        markClass(human, label);
        context.globalAlpha = strength;
        highlight.draw(context, width, height);
    }
    context.restore();
    if (pointer && (tool === 'brush' || tool === 'eraser')) drawBrush(context, pointer, brushRadius(human), tool === 'eraser');
}

function drawBrush(context: CanvasRenderingContext2D, on: Point, radius: number, erases: boolean): void {
    const at = toCanvasCoords(on.x, on.y);
    context.save();
    context.beginPath();
    context.arc(at.x, at.y, radius * viewport.zoom, 0, Math.PI * 2);
    context.lineWidth = 1.5;
    context.strokeStyle = erases && !selection.className ? '#ffffff' : classColour(selection.className ?? '');
    context.setLineDash(erases ? [4, 3] : []);
    context.stroke();
    context.restore();
}

/** Where the brush is, in image pixels; null once the pointer has left. */
export function setBrushPointer(at: Point | null): void {
    pointer = at;
    if (inHand.tool === 'brush' || inHand.tool === 'eraser') requestMoving();
}
