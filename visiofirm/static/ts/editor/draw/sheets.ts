/**
 * The still part of the canvas, kept: with thousands of shapes, drawing them
 * all for each step of a drag, of a pan or of the light round the selected one
 * takes longer than a frame.
 *
 * What the canvas shows is a pile of layers. Those that hold still between two
 * drawings are drawn once, on sheets of the canvas's size, and laid down again;
 * a pan shifts them and draws the edges that came into view.
 */
import { labelHeight } from '../../core/annotypes/styles.js';
import { preferences } from '../../core/preferences.js';
import { requestDraw } from '../state/redraw.js';
import { canvas, ctx, drawOn, viewport } from '../state/view.js';

/** A rectangle of the canvas, in CSS pixels. */
export interface Area {
    left: number;
    top: number;
    right: number;
    bottom: number;
}

export interface Layer {
    /** It may look different at any drawing: what is selected, being drawn or under the pointer. */
    moves: boolean;
    /** Draw it; what lies outside the area may be left out. */
    draw(area: Area): void;
}

/** What the sheets show: null for nothing that holds. */
let shown: { x: number; y: number; zoom: number; across: number; down: number } | null = null;
let sheets: CanvasRenderingContext2D[] = [];
/**
 * Where a strip was drawn beside what was shifted, a slanted edge or a name
 * across the seam is not quite what one drawing gives: once the view has
 * rested this long, in ms, all is drawn anew.
 */
const REST = 300;
let resting = 0;

export const wholeView = (): Area => ({ left: 0, top: 0, right: viewport.width, bottom: viewport.height });

/** Nothing on the sheets holds any more, or they are not needed: let them go. */
export function dropSheets(): void {
    window.clearTimeout(resting);
    shown = null;
    for (const sheet of sheets) sheet.canvas.remove();
    sheets = [];
}

function newSheet(across: number, down: number): CanvasRenderingContext2D {
    const sheet = document.createElement('canvas');
    sheet.width = across;
    sheet.height = down;
    // In the page beside the canvas, though never shown: its text is smoothed as the page's is.
    sheet.hidden = true;
    canvas.after(sheet);
    const context = sheet.getContext('2d');
    if (!context) throw new Error('This browser cannot draw on another canvas');
    return context;
}

/** The layers that hold still and follow one another are one. */
function piled(layers: readonly Layer[]): Array<Layer | Layer[]> {
    const pile: Array<Layer | Layer[]> = [];
    for (const layer of layers) {
        const last = pile[pile.length - 1];
        if (layer.moves) pile.push(layer);
        else if (Array.isArray(last)) last.push(layer);
        else pile.push([layer]);
    }
    return pile;
}

/** Draw the layers within a rectangle of whole pixels of the screen, in place of what is there. */
function redo(sheet: CanvasRenderingContext2D, layers: readonly Layer[], ratio: number, [x0, y0, x1, y1]: readonly number[]): void {
    if (x1 <= x0 || y1 <= y0) return;
    sheet.save();
    sheet.beginPath();
    sheet.rect(x0, y0, x1 - x0, y1 - y0);
    sheet.clip();
    sheet.clearRect(x0, y0, x1 - x0, y1 - y0);
    sheet.setTransform(ratio, 0, 0, ratio, 0, 0);
    const area = { left: x0 / ratio, top: y0 / ratio, right: x1 / ratio, bottom: y1 / ratio };
    drawOn(sheet, () => layers.forEach((layer) => layer.draw(area)));
    sheet.restore();
}

/** Move what a sheet shows by whole pixels of the screen, and draw what comes into view. */
function shift(sheet: CanvasRenderingContext2D, layers: readonly Layer[], ratio: number, dx: number, dy: number): void {
    const { width, height } = sheet.canvas;
    sheet.save();
    sheet.globalCompositeOperation = 'copy';
    sheet.drawImage(sheet.canvas, dx, dy);
    sheet.restore();
    redo(sheet, layers, ratio, dx > 0 ? [0, 0, dx, height] : [width + dx, 0, width, height]);
    if (dy < 0) redo(sheet, layers, ratio, [0, height + dy, width, height]);
    // A name with no room above its shape is written inside it: near the top that changes with the place.
    const names = preferences.show_labels && dy ? Math.ceil(2 * labelHeight() * ratio) + 1 : 0;
    redo(sheet, layers, ratio, [0, 0, width, Math.min(height, Math.max(dy, 0) + names)]);
}

/** Bring the sheets up to date with the view; `holds` when nothing else changed since the last drawing. */
function refresh(groups: ReadonlyArray<readonly Layer[]>, holds: boolean): void {
    const { width: across, height: down } = ctx.canvas;
    const ratio = window.devicePixelRatio || 1;
    const now = { x: viewport.x * ratio, y: viewport.y * ratio, zoom: viewport.zoom, across, down };
    const whole = (by: number): number | null => (Math.abs(by - Math.round(by)) < 1e-6 ? Math.round(by) : null);
    const same = shown && holds && groups.length === sheets.length && shown.zoom === now.zoom && shown.across === across && shown.down === down;
    const dx = same && shown ? whole(now.x - shown.x) : null;
    const dy = same && shown ? whole(now.y - shown.y) : null;
    if (dx !== null && dy !== null && Math.abs(dx) < across && Math.abs(dy) < down) {
        if (dx || dy) {
            groups.forEach((layers, index) => shift(sheets[index], layers, ratio, dx, dy));
            window.clearTimeout(resting);
            resting = window.setTimeout(requestDraw, REST);
        }
    } else {
        window.clearTimeout(resting);
        if (sheets.length !== groups.length || sheets.some((sheet) => sheet.canvas.width !== across || sheet.canvas.height !== down)) {
            dropSheets();
            sheets = groups.map(() => newSheet(across, down));
        }
        groups.forEach((layers, index) => redo(sheets[index], layers, ratio, [0, 0, across, down]));
    }
    shown = now;
}

/** Draw the layers, lowest first; `holds` when of the still ones only the place in the view may have changed. */
export function drawLayers(layers: readonly Layer[], holds: boolean): void {
    const pile = piled(layers);
    refresh(pile.filter((part) => Array.isArray(part)), holds);
    let next = 0;
    for (const part of pile) {
        if (!Array.isArray(part)) {
            part.draw(wholeView());
            continue;
        }
        ctx.save();
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.drawImage(sheets[next++].canvas, 0, 0);
        ctx.restore();
    }
}
