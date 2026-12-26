/**
 * What the page has the server do to stored objects, but for saving frames:
 * set a value on a track, accept proposals, delete.
 *
 * Each takes its turn (turns.ts), and once it is answered the objects here are
 * changed as well, also those of a save still to be sent: so that says what the
 * server says, and undoes nothing of it.
 */
import { api } from '../core/api.js';
import type { Annotation, FrameAttributeRange, TrackAttributeResult } from '../core/types.js';
import { retryable } from '../editor/shared/saves.js';
import { changeStates, claim } from './edits.js';
import { changeInPlace, changed, type Change } from './state/change.js';
import { clip, indexOf } from './state/clip.js';
import { annotationsChanged, inView } from './state/frames.js';
import { projectName } from './state/page.js';
import { setTrackValue } from './state/tracks.js';
import { unsent } from './state/unsent.js';
import { changedHere } from './state/versions.js';
import { inTurn, saidIfLong } from './turns.js';

/**
 * Do to these frames of the page, or to all, what was done on the server. What undo goes back to is changed as
 * well, but not for a change that itself is undone before those states are reached.
 */
export function changeHere(videoId: number, change: Change, frames: ReadonlySet<number> | null, isUndoable = false): void {
    for (const [frame, save] of unsent.get(videoId) ?? []) {
        if (frames && !frames.has(frame)) continue;
        const kept = save.flatMap(({ object, copy }) => changed([copy], change).map((now) => ({ object, copy: now })));
        // The objects show again when the video is opened before the save is through.
        for (const { object } of save) changeInPlace([object], change);
        save.splice(0, save.length, ...kept);
    }
    if (clip.id !== videoId) return;
    const indexes = frames ? [...frames].map(indexOf) : inView.all.keys();
    for (const index of indexes) {
        if (index === undefined) continue;
        changeInPlace(inView.all[index] ?? [], change);
        if (!isUndoable) changeStates(index, change);
    }
    annotationsChanged();
}

/** What to do here for an answer; `frames`, where it tells them. */
interface Answered {
    change: Change;
    frames?: readonly number[];
}

/** Send such a request; `asked` is what it does, should its answer be lost. */
function changeStored<T>(videoId: number, asked: Change, request: () => Promise<T>, answered: (answer: T) => Answered): Promise<T> {
    return saidIfLong(inTurn(videoId, async () => {
        let answer: T;
        try {
            answer = await request();
        } catch (error) {
            // Whether it was done shows before the next save of a frame.
            if (retryable(error)) changedHere(videoId, asked, null, false);
            throw error;
        }
        const { change, frames } = answered(answer);
        const on = frames ? new Set(frames) : null;
        changedHere(videoId, change, on, true);
        changeHere(videoId, change, on);
        return answer;
    }));
}

/** Set, or without a value take away, one of the objects of a track. */
const valueOf = (trackId: number, key: string, value: unknown): Change => ({
    of: ({ track_id }) => track_id === trackId,
    to: (annotation) => {
        const { [key]: _old, ...others } = annotation.attributes ?? {};
        annotation.attributes = value === undefined || value === null ? others : { ...others, [key]: value };
    },
});

/** Set a value of all of a track, or with `from` of its frames from there on, as far as that says. */
export function saveAttribute(
    videoId: number, trackId: number, key: string, value: unknown, from?: { frame: number; until: FrameAttributeRange },
): Promise<TrackAttributeResult> {
    const request = (): Promise<TrackAttributeResult> => api.videos.setTrackAttribute(projectName, trackId, key, value, from?.frame, from?.until);
    if (from) {
        return changeStored(videoId, valueOf(trackId, key, value), request,
            (result) => ({ change: valueOf(trackId, key, result.value), frames: result.frames }));
    }
    return saidIfLong(inTurn(videoId, async () => {
        const result = await request();
        if (clip.id === videoId) setTrackValue(trackId, key, result.value);
        return result;
    }));
}

/** Accept every proposal of a video; how many there were. */
export async function acceptProposals(videoId: number): Promise<number> {
    const change: Change = { of: ({ isPreannotation }) => isPreannotation === true, to: claim };
    const { accepted } = await changeStored(videoId, change,
        () => api.predictions.accept(projectName, { min_confidence: 0, video_id: videoId }), () => ({ change }));
    return accepted;
}

/** Delete these objects, as the server was read to have them; how many were still there. */
export async function deleteStored(videoId: number, annotations: readonly Annotation[]): Promise<number> {
    const ids = new Set(annotations.flatMap(({ id }) => id ?? []));
    const change: Change = { of: ({ id }) => id != null && ids.has(id) };
    const { changed: deleted } = await changeStored(videoId, change,
        () => api.annotations.delete(projectName, [...ids]), () => ({ change }));
    return deleted;
}
