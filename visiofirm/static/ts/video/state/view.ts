/** The canvas and how it shows the video: where, how large, and with which guides. */
import { contextOf } from '../../core/canvas.js';
import { requireId } from '../../core/dom.js';
import type { Point } from '../../core/types.js';
import { requestDraw } from './redraw.js';

export const canvas = requireId<HTMLCanvasElement>('video-canvas');
export const ctx = contextOf(canvas);
export const stage = canvas.parentElement ?? canvas;

interface View {
    /** Where the picture's corner is on the canvas. */
    x: number;
    y: number;
    zoom: number;
    minZoom: number;
    maxZoom: number;
    /** The size of the canvas. */
    width: number;
    height: number;
    /** How much of the width the tools take, on the right. */
    tools: number;
    /** The size of the video's picture; none before one is there. */
    picture: { width: number; height: number };
}

const state: View = { x: 0, y: 0, zoom: 1, minZoom: 0.1, maxZoom: 8, width: 0, height: 0, tools: 0, picture: { width: 0, height: 0 } };

export const viewport: Readonly<View> = state;

/** Centre the picture when it is smaller than the canvas; keep it on screen when larger. */
function changed(): void {
    const place = (at: number, size: number, room: number): number =>
        (size <= room ? (room - size) / 2 : Math.min(0, Math.max(room - size, at)));
    state.x = place(state.x, state.picture.width * state.zoom, state.width);
    state.y = place(state.y, state.picture.height * state.zoom, state.height);
    requestDraw();
}

/** Show the picture at this place and zoom. */
export function showAt(view: { x: number; y: number; zoom?: number }): void {
    Object.assign(state, view);
    changed();
}

/** Zoom by a factor, within the limits; the point `at` of the canvas stays where it is, else the picture's corner. */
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

export function sizeView(width: number, height: number, tools: number): void {
    Object.assign(state, { width, height, tools });
    changed();
}

/** The picture has this size now: another video's is shown whole. */
export function setPicture(width: number, height: number): void {
    state.picture = { width, height };
    resetView();
}

/** The zoom that shows the whole picture in the middle, clear of the tools on the right. */
export function fitZoom(): number {
    const margin = 24;
    return Math.min(
        (state.width - (margin + state.tools) * 2) / state.picture.width, (state.height - margin * 2) / state.picture.height);
}

export function resetView(): void {
    if (!state.picture.width) return;
    state.zoom = fitZoom();
    changed();
}

const gridState = { shown: false };
export const grid: Readonly<typeof gridState> = gridState;

export function showGrid(shown: boolean): void {
    gridState.shown = shown;
    requestDraw();
}

/** An empty canvas of the view's size, for the drawing that follows at once: it is blank from the moment it takes another. */
export function clearCanvas(): void {
    if (canvas.width !== state.width || canvas.height !== state.height) {
        canvas.width = state.width;
        canvas.height = state.height;
    } else {
        ctx.clearRect(0, 0, state.width, state.height);
    }
}

export const toImageCoords = (x: number, y: number): Point =>
    ({ x: (x - state.x) / state.zoom, y: (y - state.y) / state.zoom });
export const toCanvasCoords = (x: number, y: number): Point =>
    ({ x: state.x + x * state.zoom, y: state.y + y * state.zoom });

/** The nearest point of the picture. */
export const onPicture = ({ x, y }: Point): Point => ({
    x: Math.max(0, Math.min(x, state.picture.width)), y: Math.max(0, Math.min(y, state.picture.height)),
});
