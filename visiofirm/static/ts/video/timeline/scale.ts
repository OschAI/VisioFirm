/** Which part of the video the timeline shows, and where each frame is on it, in CSS pixels. */
import { requireId } from '../../core/dom.js';
import { clip, lastIndex } from '../state/clip.js';
import { inView } from '../state/frames.js';
import { requestTimeline } from '../state/redraw.js';

export const canvas = requireId<HTMLCanvasElement>('timeline-canvas');

/** The names of the rows, left of the frames. */
export const GUTTER = 104;
const MAX_ZOOM_FRAME_PX = 40;

const state = { width: canvas.clientWidth, zoom: 1, offset: 0, top: 0 };
export const scale: Readonly<typeof state> = state;

/** The room for the frames. */
const room = (): number => state.width - GUTTER;
export const frameWidth = (): number => (room() * state.zoom) / Math.max(1, clip.frames.length);
/** Canvas x of the left edge of the frame at `index`. */
export const xOf = (index: number): number => GUTTER + state.offset + index * frameWidth();
/** Index of the frame under canvas x, clamped to the video. */
export const indexAt = (x: number): number =>
    Math.max(0, Math.min(lastIndex(), Math.floor((x - GUTTER - state.offset) / frameWidth())));

/** The zoom that gives each frame all the room it needs; a short video has it from the start. */
const maxZoom = (): number => Math.max(1, (MAX_ZOOM_FRAME_PX * clip.frames.length) / Math.max(1, room()));

function show(zoom: number, offset: number): void {
    state.zoom = Math.max(1, Math.min(maxZoom(), zoom));
    state.offset = Math.min(0, Math.max(room() - room() * state.zoom, offset));
    requestTimeline();
}

export const canZoomIn = (): boolean => state.zoom < maxZoom();
export const canZoomOut = (): boolean => state.zoom > 1;

/** Zoom around a canvas x position, keeping the frame under it in place. */
export function zoomTimeline(factor: number, aroundX = GUTTER + room() / 2): void {
    if (!clip.frames.length) return;
    const zoom = Math.max(1, Math.min(maxZoom(), state.zoom * factor));
    const anchor = aroundX - GUTTER;
    show(zoom, anchor - ((anchor - state.offset) * zoom) / state.zoom);
}

export const scrollTimeline = (by: number): void => show(state.zoom, state.offset + by);
/** Show the rows from this far down on. */
export function scrollRows(top: number): void {
    state.top = top;
    requestTimeline();
}
/** Show the whole video. */
export const showAll = (): void => show(1, 0);

/** The canvas takes this width on the page. */
export function sizeTimeline(width: number): void {
    state.width = width;
    show(state.zoom, state.offset);
}

/** Scroll so the playhead stays in view while it moves. */
export function followPlayhead(): void {
    const x = xOf(inView.index);
    if (x < GUTTER || x + frameWidth() > state.width) scrollTimeline(room() / 3 - (x - GUTTER));
}
