/** The frames selected on the timeline, for tracking or deleting through. */
import { lastIndex } from './clip.js';
import { inView } from './frames.js';
import { requestTimeline } from './redraw.js';

/** By index, both ends included. */
export interface FrameRange {
    start: number;
    end: number;
}

const state: { selected: FrameRange | null; looping: boolean } = { selected: null, looping: false };
const listeners: Array<() => void> = [];

export const range: Readonly<typeof state> = state;

export function onRange(listener: () => void): void {
    listeners.push(listener);
}

export function setRange(selected: FrameRange | null): void {
    state.selected = selected;
    requestTimeline();
    for (const listener of listeners) listener();
}

/** Whether the range is played over and over, or the whole video without one. */
export function setLooping(on: boolean): void {
    state.looping = on;
}

/** The frame that playing goes to after one; null when that is the end. */
export function playedAfter(index: number): number | null {
    const { start, end } = (state.looping && state.selected) || { start: 0, end: lastIndex() };
    const next = index + 1;
    if (next >= start && next <= end) return next;
    return state.looping ? start : null;
}

/** Start or end the range on the shown frame; the other end stays, or runs to the video's edge. */
export function markRange(edge: 'start' | 'end'): void {
    const here = inView.index;
    setRange(edge === 'start'
        ? { start: here, end: Math.max(here, state.selected?.end ?? lastIndex()) }
        : { start: Math.min(here, state.selected?.start ?? 0), end: here });
}
