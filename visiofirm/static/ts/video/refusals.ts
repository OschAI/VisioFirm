/** Telling of frames the server refused, and going to them. */
import { plural } from '../core/dom.js';
import type { FailureNote } from '../editor/shared/saves.js';
import { openFrame } from './loading.js';
import { clip, frameNumber } from './state/clip.js';
import { inView } from './state/frames.js';
import { refusalOf, refusedFrames } from './state/refused.js';
import { select } from './state/selection.js';

/** Go to a frame, and select what was refused of it: the panel says why. */
async function goToRefused(videoId: number, frame: number): Promise<void> {
    await openFrame(videoId, frame);
    if (clip.id !== videoId || frameNumber(inView.index) !== frame) return;
    select(inView.annotations.find((annotation) => refusalOf(annotation) !== null) ?? null);
}

/** What the note about a video's refused save says, and where it leads. */
export function refusedNote(videoId: number): FailureNote {
    const frames = [...refusedFrames(videoId)].sort(([a], [b]) => a - b);
    const [first] = frames;
    if (!first) return {};
    const [frame, { reason }] = first;
    const which = frames.length === 1 ? `Frame ${frame}` : `${plural(frames.length, 'frame')}, the first ${frame}`;
    // One after another, round to the first again.
    const next = (): number => {
        const left = [...refusedFrames(videoId).keys()].sort((a, b) => a - b);
        const here = clip.id === videoId ? frameNumber(inView.index) : -1;
        return left.find((number) => number > here) ?? left[0] ?? frame;
    };
    return {
        body: `${which}: ${reason}. It is kept in this tab; all the rest is saved.`,
        actions: [{
            label: frames.length === 1 ? `Go to frame ${frame}` : 'Go to the next one', keep: true,
            run: () => void goToRefused(videoId, next()),
        }],
    };
}
