/**
 * Editing a whole track: splitting it at a frame, merging it into another, giving it another class, deleting it;
 * each with its way back, which is one step as well.
 */
import { copyShapes } from '../core/annotypes/identity.js';
import { api } from '../core/api.js';
import type { TrackPutBack, TrackValues } from '../core/api/videos.js';
import { plural } from '../core/dom.js';
import type { Annotation, VideoTrack } from '../core/types.js';
import { retryable } from '../editor/shared/saves.js';
import { vfConfirm } from '../ui/dialog.js';
import { deleteConfirmed } from '../ui/preferenceForm.js';
import { notify, notifyError } from '../ui/tray.js';
import { changeStates, forgetEdits, trackEdited, type Back } from './edits.js';
import { savedFirst } from './savedFirst.js';
import { reloadAnnotations } from './saving.js';
import { changeInPlace, type Change } from './state/change.js';
import { clip, frameNumber, indexOf } from './state/clip.js';
import { inView } from './state/frames.js';
import { projectName } from './state/page.js';
import { trackOf } from './state/tracks.js';
import { askWhole, changeWhole, putBack, type Edit } from './wholeTracks.js';

/** A track as the timeline has it: the frames it is on, by their index. */
export interface TrackFrames { trackId: number | null }

type Values = VideoTrack['attributes'];
const same = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b);
const valuesOf = ({ label, attributes }: TrackValues): TrackValues => ({ label, attributes: { ...attributes } });

/** A track that was gone and was made again has another number since. */
const renumbered = new Map<number, number>();
function trackNow(id: number): VideoTrack | undefined {
    for (let next = renumbered.get(id); next !== undefined; next = renumbered.get(id)) id = next;
    return trackOf({ track_id: id });
}

/** Read what the server has, now or once there is a connection again. */
async function readAgain(): Promise<boolean> {
    try {
        await reloadAnnotations();
        return true;
    } catch {
        window.addEventListener('online', () => void readAgain(), { once: true });
        return false;
    }
}

/** Do it; when it could not be, say so, over what the server has: with no answer, it may have been done. */
async function attempt(what: string, run: () => Promise<Back | null>): Promise<Back | null> {
    try {
        return await run();
    } catch (error) {
        const isRead = await readAgain();
        if (!retryable(error)) notifyError(what, error);
        else if (isRead) notifyError(what, error, { body: 'The server gave no answer. The timeline shows what it has now: all of it is done, or nothing.' });
        else notifyError(what, error, { body: 'The server gave no answer: all of it is done, or nothing. Read the video again to see which.', retry: () => void readAgain() });
        return null;
    }
}

/** A way back, once the frames are saved. */
const way = (videoId: number, run: () => Promise<Back | null>): Back => async () => {
    if (clip.id !== videoId || !(await savedFirst('Track not changed back')) || clip.id !== videoId) return null;
    return attempt('Could not change the track back', run);
};

const toTrack = (from: number, to: number): Change =>
    ({ of: ({ track_id }) => track_id === from, to: (annotation) => { annotation.track_id = to; } });

/** Put all of a track on another one. */
async function join(videoId: number, from: VideoTrack, into: VideoTrack): Promise<Back | null> {
    const [source, before] = [{ ...from, ...valuesOf(from) }, valuesOf(into)];
    const answer = await changeWhole(videoId, [from.id, into.id],
        (etags) => api.videos.mergeTracks(projectName, from.id, into.id, etags), () => toTrack(from.id, into.id), [from.id]);
    if (!answer?.track) return null;
    const after = valuesOf(answer.track);
    return way(videoId, () => separate(videoId, Object.keys(answer.etags).map(Number), source, into.id, { before, after }));
}

/** Take a track's objects on these frames off another one again, which loses the values it got with them. */
async function separate(
    videoId: number, frames: readonly number[], source: VideoTrack, from: number, had: Record<'before' | 'after', TrackValues>,
): Promise<Back | null> {
    const track = trackNow(from);
    if (!track) return null;
    const edit: Edit = (annotations) => changeInPlace(annotations, toTrack(track.id, source.id));
    const attributes: Values = { ...track.attributes };
    for (const key of Object.keys(had.after.attributes)) {
        if (!(key in had.before.attributes) && same(attributes[key], had.after.attributes[key])) delete attributes[key];
    }
    const tracks: TrackPutBack[] = [{ id: source.id, ...valuesOf(source), was: null }];
    if (!same(attributes, track.attributes)) tracks.push({ id: track.id, label: track.label, attributes, was: valuesOf(track) });
    const now = await putBack(videoId, new Map(frames.map((frame) => [frame, edit])), tracks);
    const made = now?.get(source.id);
    if (!made) return null;
    renumbered.set(source.id, made.id);
    // What undo goes back to on these frames was put on the other track with them.
    for (const frame of frames) changeStates(indexOf(frame) ?? -1, toTrack(track.id, made.id));
    return way(videoId, () => again(made.id, from, (one, other) => join(videoId, one, other)));
}

/** Do something with two tracks that were there. */
async function again(
    one: number, other: number, run: (one: VideoTrack, other: VideoTrack) => Promise<Back | null>,
): Promise<Back | null> {
    const [first, second] = [trackNow(one), trackNow(other)];
    return first && second ? run(first, second) : null;
}

async function split(videoId: number, track: VideoTrack, frame: number): Promise<Back | null> {
    const answer = await changeWhole(videoId, [track.id], (etags) => api.videos.splitTrack(projectName, track.id, frame, etags),
        ({ track: made }) => toTrack(track.id, made?.id ?? track.id));
    const made = answer?.track;
    if (!made) return null;
    const isLong = Object.keys(answer.etags).length > clip.atOnce;
    return way(videoId, async () => {
        const back = await again(made.id, track.id, (one, other) => join(videoId, one, other));
        if (!back || !isLong) return back;
        // Too many frames to put back as they were on the new track: it is split anew.
        return way(videoId, async () => {
            const whole = trackNow(track.id);
            return whole ? split(videoId, whole, frame) : null;
        });
    });
}

/** The objects of a track, by the number of their frame. */
function objectsOf(trackId: number): Map<number, Annotation[]> {
    const found = new Map<number, Annotation[]>();
    for (const [index, annotations] of inView.all.entries()) {
        const own = annotations.filter(({ track_id }) => track_id === trackId);
        if (own.length) found.set(frameNumber(index), copyShapes(own));
    }
    return found;
}

async function remove(videoId: number, track: VideoTrack): Promise<Back | null> {
    const source = { ...track, ...valuesOf(track) };
    let objects = new Map<number, Annotation[]>();
    const answer = await changeWhole(videoId, [track.id], (etags) => {
        objects = objectsOf(track.id);
        return api.videos.deleteTrack(projectName, track.id, etags);
    }, () => ({ of: ({ track_id }) => track_id === track.id }), [track.id]);
    return answer && way(videoId, () => bringBack(videoId, source, objects));
}

async function bringBack(videoId: number, source: VideoTrack, objects: ReadonlyMap<number, Annotation[]>): Promise<Back | null> {
    const edits = new Map([...objects].map(([frame, own]): [number, Edit] => [frame, (annotations) => { annotations.push(...copyShapes(own)); }]));
    const now = await putBack(videoId, edits, [{ id: source.id, ...valuesOf(source), was: null }]);
    const made = now?.get(source.id);
    if (!made) return null;
    renumbered.set(source.id, made.id);
    return way(videoId, async () => {
        const track = trackNow(made.id);
        return track ? remove(videoId, track) : null;
    });
}

/** What a class change leaves behind: the class, the track's values and those of its objects, by the number of their frame. */
interface Look extends TrackValues { values: ReadonlyMap<number, Annotation['attributes']> }
const lookOf = (track: VideoTrack): Look => ({
    ...valuesOf(track), values: new Map([...objectsOf(track.id)].map(([frame, [object]]) => [frame, object?.attributes])),
});

async function relabel(videoId: number, track: VideoTrack, label: string): Promise<Back | null> {
    const had = lookOf(track);
    if (!(await askWhole(videoId, [track.id], (etags) => api.videos.relabelTrack(projectName, track.id, label, etags)))) return null;
    // Which values the other class has a place for, the server says.
    await reloadAnnotations();
    return way(videoId, () => wear(videoId, track.id, had));
}

/** Give a track a class and values that it had. */
async function wear(videoId: number, trackId: number, look: Look): Promise<Back | null> {
    const track = trackNow(trackId);
    if (!track) return null;
    const had = lookOf(track);
    const editOf = (frame: number): Edit => (annotations) => {
        for (const annotation of annotations) {
            if (annotation.track_id !== track.id) continue;
            annotation.label = look.label;
            // On a frame that got the track since, they are its own.
            if (look.values.has(frame)) annotation.attributes = structuredClone(look.values.get(frame));
        }
    };
    const edits = new Map([...had.values.keys()].map((frame) => [frame, editOf(frame)]));
    const now = await putBack(videoId, edits, [{ id: track.id, ...valuesOf(look), was: valuesOf(track) }]);
    return now && way(videoId, () => wear(videoId, trackId, had));
}

/** Whether to go on where the track is on more frames than one save can put back: then there is no undo. */
const sureWithoutUndo = (name: string, act: string, frames: number): Promise<boolean> => vfConfirm({
    title: `${act}, with no undo?`, confirm: act, danger: true,
    body: `${name} is on ${plural(frames, 'frame')}, and at most ${clip.atOnce} can be put back at once. What you did in this video before cannot be undone after it either.`,
});

/** What is said around an edit: when it fails, once it is done, and on the button that goes on without undo. */
interface Words { failed: string; done: string; act: string }

/** Do it, once the frames are saved, so that every object has its track; and keep the way back. */
async function edit(
    words: Words, row: TrackFrames, name: string, run: (videoId: number, track: VideoTrack) => Promise<Back | null>, isPutBack = true,
): Promise<void> {
    const videoId = clip.id;
    if (videoId === null || !(await savedFirst(words.failed)) || clip.id !== videoId) return;
    const frames = row.trackId === null ? 0 : objectsOf(row.trackId).size;
    const isUndoable = !isPutBack || frames <= clip.atOnce;
    if (!isUndoable && (!(await sureWithoutUndo(name, words.act, frames)) || clip.id !== videoId)) return;
    const track = trackOf({ track_id: row.trackId });
    if (!track) return;
    const back = await attempt(words.failed, () => run(videoId, track));
    if (!back || clip.id !== videoId) return;
    if (isUndoable) trackEdited(back);
    else forgetEdits();
    notify({ tone: 'ok', title: words.done, body: isUndoable ? 'Undo takes it back.' : 'It cannot be undone.' });
}

export const splitTrack = (row: TrackFrames, name: string, at: number): Promise<void> => edit(
    { failed: 'Track not split', done: `${name} is split at frame ${frameNumber(at)}`, act: 'Split' }, row, name,
    (videoId, track) => split(videoId, track, frameNumber(at)), false);

export const mergeTracks = (row: TrackFrames, name: string, into: TrackFrames, intoName: string): Promise<void> => edit(
    { failed: 'Tracks not merged', done: `${name} is part of ${intoName} now`, act: 'Merge' }, row, name,
    async (videoId, track) => {
        const target = trackOf({ track_id: into.trackId });
        return target ? join(videoId, track, target) : null;
    });

export const reclassTrack = (row: TrackFrames, name: string, label: string): Promise<void> => edit(
    { failed: 'Class not changed', done: `${name} is of the class ${label} now`, act: 'Change class' }, row, name,
    (videoId, track) => relabel(videoId, track, label));

export async function deleteTrack(row: TrackFrames, name: string): Promise<void> {
    if (await deleteConfirmed(name, 'track')) await edit({ failed: 'Track not deleted', done: `${name} is deleted`, act: 'Delete' }, row, name, remove);
}
