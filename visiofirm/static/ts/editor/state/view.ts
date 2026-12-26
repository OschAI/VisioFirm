/** The canvas and how it shows the image: where, how large, and with which guides. */
import { contextOf } from '../../core/canvas.js';
import { requireId } from '../../core/dom.js';
import type { Obb } from '../../core/annotypes/obbHandles.js';
import type { Annotation, Point } from '../../core/types.js';
import { inView } from './image.js';
import { requestDraw, requestMoving } from './redraw.js';

export const canvas = requireId<HTMLCanvasElement>('labeling-canvas');
/** What everything is drawn on: the canvas, or for a while another one (`drawOn`). */
export let ctx = contextOf(canvas);

/** Have what `draw` draws go to another canvas of the same size. */
export function drawOn(other: CanvasRenderingContext2D, draw: () => void): void {
    const own = ctx;
    ctx = other;
    try {
        draw();
    } finally {
        ctx = own;
    }
}

interface Viewport {
    /** Where the image's corner is on the canvas. */
    x: number;
    y: number;
    zoom: number;
    minZoom: number;
    maxZoom: number;
    /** Zoom at which the image fits the canvas; the reset target. */
    fitZoom: number;
    /** Logical (CSS pixel) canvas size. The backing store is this times devicePixelRatio; drawing code works in
     *  logical pixels because `clearCanvas` scales the context. */
    width: number;
    height: number;
    /** How much of the width the tools take, on the right: a picture that has the room stays clear of them. */
    tools: number;
}

const state: Viewport = { x: 0, y: 0, zoom: 1, minZoom: .1, maxZoom: 20, fitZoom: 1, width: 0, height: 0, tools: 0 };

export const viewport: Readonly<Viewport> = state;

/** Round a picture that is shown whole, and between it and the tools, as many pixels: room for a handle at its rim. */
const MARGIN = 12;

/** Where the picture begins: in the middle, but clear of the tools when it can be; one that is wider goes on under them. */
function across(at: number, size: number): number {
    const free = state.width - state.tools;
    return size < free ? Math.min((state.width - size) / 2, Math.max(0, free - size - MARGIN)) : Math.max(free - size, Math.min(0, at));
}

/** Keep the picture in the middle when it is smaller than the canvas, and without a gap at its edges when larger. */
function changed(): void {
    const { picture } = inView;
    if (picture) {
        const down = picture.height * state.zoom;
        state.x = across(state.x, picture.width * state.zoom);
        state.y = down < state.height ? (state.height - down) / 2 : Math.max(state.height - down, Math.min(0, state.y));
    }
    requestMoving();
}

/** Move the image by whole pixels of the screen: what is drawn already can be moved with it. */
export function moveView(x: number, y: number): void {
    const ratio = window.devicePixelRatio || 1;
    state.x += Math.round((x - state.x) * ratio) / ratio;
    state.y += Math.round((y - state.y) * ratio) / ratio;
    changed();
}

/** Show the image at this place and zoom. */
export function showAt({ x, y, zoom }: { x: number; y: number; zoom: number }): void {
    Object.assign(state, { x, y, zoom });
    changed();
}

/** Zoom by a factor, within the limits; the point `at` of the canvas stays where it is, else the image's corner. */
export function zoomBy(factor: number, at?: Point): void {
    const zoom = Math.max(state.minZoom, Math.min(state.maxZoom, state.zoom * factor));
    if (at) {
        const under = toImageCoords(at.x, at.y);
        state.x = at.x - under.x * zoom;
        state.y = at.y - under.y * zoom;
    }
    state.zoom = zoom;
    changed();
}

/**
 * The canvas takes this size on the page, at once: a press before the next
 * drawing has to be where the view says it is.
 */
export function sizeView(width: number, height: number, tools: number): void {
    Object.assign(state, { width, height, tools });
    // Exactly the size we draw into, so getBoundingClientRect and the backing
    // store agree and mouse mapping needs no correction factor.
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    changed();
}

/**
 * An empty canvas, as large as the view and as fine as the screen is now, for
 * the drawing that follows at once: a canvas is blank from the moment it takes
 * another size.
 */
export function clearCanvas(): void {
    const { width, height } = state;
    const ratio = window.devicePixelRatio || 1;
    const [across, down] = [Math.round(width * ratio), Math.round(height * ratio)];
    if (canvas.width !== across || canvas.height !== down) {
        canvas.width = across;
        canvas.height = down;
    }
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
}

/** The zoom at which a picture fits the canvas, with a margin, beside the tools. */
export const fitZoomOf = (picture: { width: number; height: number }): number =>
    Math.min((state.width - state.tools - 2 * MARGIN) / picture.width, (state.height - 2 * MARGIN) / picture.height);

/** The zoom limits follow the image that has to fit. */
export function fitTo(picture: { width: number; height: number }): void {
    state.fitZoom = fitZoomOf(picture);
    state.minZoom = state.fitZoom * 0.5;
    state.zoom = Math.max(state.minZoom, state.zoom);
    changed();
}

export const GRID_SIZE = 5;
const gridState = { shown: false };
export const grid: Readonly<typeof gridState> = gridState;

export function showGrid(shown: boolean): void {
    gridState.shown = shown;
    requestDraw();
}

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
