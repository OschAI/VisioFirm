/** The video that is open: which one, and its frames. */
import type { FrameSummary } from '../../core/types.js';
import { requestTimeline } from './redraw.js';

interface Clip {
    /** null before the first is opened. */
    id: number | null;
    name: string;
    fps: number;
    /** Of its pictures, in pixels. */
    width: number;
    height: number;
    /** In order; none while it loads. */
    frames: readonly FrameSummary[];
    /** How many of them one save holds at most. */
    atOnce: number;
}

const state: Clip = { id: null, name: '', fps: 30, width: 0, height: 0, frames: [], atOnce: 0 };
let indexOfNumber = new Map<number, number>();

export const clip: Readonly<Clip> = state;

/** Another video, whose frames follow with `setFrames`. */
export function openClip(id: number, name: string, fps: number): void {
    Object.assign(state, { id, name, fps });
    setFrames([]);
}

/** Once the server told it. */
export function setSize({ width, height }: Pick<Clip, 'width' | 'height'>): void {
    Object.assign(state, { width, height });
}

export function setFrames(frames: FrameSummary[]): void {
    state.frames = [...frames].sort((a, b) => a.frame_number - b.frame_number);
    indexOfNumber = new Map(state.frames.map((frame, index) => [frame.frame_number, index]));
    requestTimeline();
}

export function setAtOnce(frames: number): void {
    state.atOnce = frames;
}

export const lastIndex = (): number => state.frames.length - 1;
/** The number the server knows a frame by; 0 for one that is not there. */
export const frameNumber = (index: number): number => state.frames[index]?.frame_number ?? 0;
export const indexOf = (number: number): number | undefined => indexOfNumber.get(number);

/** The index of the first frame that `reached` is true of, as of all after it; the last one when it is of none. */
function firstIndex(reached: (frame: FrameSummary) => boolean): number {
    let [low, high] = [0, Math.max(0, lastIndex())];
    while (low < high) {
        const middle = (low + high) >> 1;
        const frame = state.frames[middle];
        if (frame && reached(frame)) high = middle;
        else low = middle + 1;
    }
    return low;
}

/** When a frame begins, in seconds from the video's first picture. */
export const secondsOf = (index: number): number => state.frames[index]?.timestamp ?? 0;
/** When its picture is shown for certain, away from where it begins and ends. */
export const middleOf = (index: number): number => state.frames[index]?.seek_to ?? 0;
/** The index of the frame whose picture begins at a time: a file rounds its times, so the closest `timestamp` need not be it. */
export const beginningAt = (seconds: number): number => firstIndex((frame) => frame.seek_to > seconds);
/** Whether the picture that begins at a time is that of a frame; several frames can have the same one. */
export const isPictureOf = (index: number, seconds: number): boolean =>
    middleOf(index) > seconds && middleOf(beginningAt(seconds)) === middleOf(index);
/** The index of the frame that is shown at any time. */
export function shownAt(seconds: number): number {
    const next = firstIndex((frame) => frame.timestamp > seconds);
    return secondsOf(next) > seconds ? Math.max(0, next - 1) : next;
}

/** The index of the frame closest to a number, the earlier of two. */
export function nearestIndex(number: number): number {
    const low = firstIndex((frame) => frame.frame_number >= number);
    return low > 0 && number - frameNumber(low - 1) <= Math.abs(frameNumber(low) - number) ? low - 1 : low;
}
