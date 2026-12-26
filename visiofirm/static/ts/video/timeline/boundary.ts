/** The edges between the values of a per-frame attribute, which the pointer drags to other frames. */
import { frameNumber } from '../state/clip.js';
import { requestTimeline } from '../state/redraw.js';
import type { AttributeMove } from '../moveAttribute.js';
import { timelineLayout, type AttributeLane, type LaneSegment, type Layout } from './layout.js';
import { indexAt, scale, xOf } from './scale.js';

/** How close to an edge a press takes hold of it. */
const REACH = 7;

interface Held {
    lane: AttributeLane;
    /** Which of the lane's values begins at the edge. */
    place: number;
    /** The frames of the track, which the edge goes to. */
    frames: readonly number[];
    /** Where the edge is now. */
    at: number;
}

let held: Held | null = null;

export const isHoldingBoundary = (): boolean => held !== null;

/** Take hold of the edge at a place, if there is one. */
export function holdBoundary(x: number, y: number, { rows }: Layout): boolean {
    for (const { lanes, frames } of rows) {
        const lane = lanes.find((candidate) => candidate.scope === 'frame' && y >= candidate.y && y <= candidate.y + candidate.height);
        if (!lane) continue;
        const place = lane.segments.findIndex(({ start }, index) => index > 0 && Math.abs(xOf(start) - x) <= REACH);
        if (place > 0) held = { lane, place, frames, at: lane.segments[place].start };
        return place > 0;
    }
    return false;
}

/** Move the edge held to the closest frame of its track, between the edges beside it. */
export function moveBoundary(x: number): void {
    if (!held) return;
    const { lane: { segments }, place, frames } = held;
    const [before, own] = [segments[place - 1], segments[place]];
    const low = before.start + 1;
    const high = segments[place + 1]?.start ?? own.end - 1;
    const wanted = Math.max(low, Math.min(high, indexAt(x)));
    const near = frames.filter((frame) => frame >= low && frame <= high)
        .reduce((best, frame) => (Math.abs(frame - wanted) < Math.abs(best - wanted) ? frame : best), own.start);
    if (near === held.at) return;
    held.at = near;
    requestTimeline();
}

/** Let go of the edge: what is to be changed on the frames, or null when it is where it was. */
export function dropBoundary(): AttributeMove | null {
    if (!held) return null;
    const { lane: { trackId, key, segments }, place, at } = held;
    held = null;
    requestTimeline();
    const { start, value } = segments[place];
    if (at === start) return null;
    return { trackId, key, value, previous: segments[place - 1].value, from: frameNumber(start), to: frameNumber(at) };
}

/** The values of a lane as they are drawn: with the edge that is dragged where it is now. */
export function movedLane(lane: AttributeLane): LaneSegment[] {
    if (held?.lane.trackId !== lane.trackId || held.lane.key !== lane.key) return lane.segments;
    const { place, at } = held;
    return lane.segments.map((segment, index) => ({
        ...segment, ...(index === place - 1 ? { end: at } : {}), ...(index === place ? { start: at } : {}),
    }));
}

/** Every edge that can be dragged, and where it is on the timeline, for checking. */
export const laneBoundaries = (): Array<{ trackId: number; key: string; frameIndex: number; frameNumber: number; x: number; y: number }> =>
    timelineLayout().rows.flatMap(({ lanes }) => lanes).filter(({ scope }) => scope === 'frame')
        .flatMap(({ trackId, key, segments, y, height }) => segments.slice(1).map(({ start }) => ({
            trackId, key, frameIndex: start, frameNumber: frameNumber(start), x: xOf(start), y: y + height / 2 - scale.top,
        })));
