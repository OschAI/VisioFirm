/** Saving the frames edited, and reading them again without losing what is not saved yet. */
import { copyShapes } from '../core/annotypes/identity.js';
import { api, ApiError } from '../core/api.js';
import { latest, type IsLatest } from '../core/latest.js';
import { plural } from '../core/dom.js';
import type { Annotation } from '../core/types.js';
import { isAsked } from '../editor/shared/conflict.js';
import { isStale, isUnheard, retryable, setEdits, trackSave } from '../editor/shared/saves.js';
import { changeHere } from './changes.js';
import { keepStacks } from './edits.js';
import { isHolding } from './letGo.js';
import { clip, frameNumber, indexOf } from './state/clip.js';
import { annotationsOn, dropEdits, editedAfter, editsNow, inView, setAll, takeUnsaved } from './state/frames.js';
import { projectName } from './state/page.js';
import { clearRefused, markRefused, refusedFrames } from './state/refused.js';
import { select, selection } from './state/selection.js';
import { relabelTrack, setTracks } from './state/tracks.js';
import { dropSave, unsent, type FrameSave } from './state/unsent.js';
import {
    ask, askedAbout, dropQuestion, maybeStored, outdatedFrames, renewVersion, setVersion, showVersion, tagOf, type Theirs,
} from './state/versions.js';
import { trackOfSaved } from './tracks.js';
import { inTurn, saidIfLong } from './turns.js';

export const videoKey = (videoId: number): string => `video:${videoId}`;
/** One frame of it, by its number. */
export const frameKey = (videoId: number, frame: number): string => `${videoKey(videoId)}/${frame}`;
export const videoIdOf = (key: string): number => Number(key.split(':')[1]);

/** The videos asked for: what comes for one after a later one was opened is not shown. */
export const videosAsked = latest();
/** Breaks off the reads of the open video. */
let leaving = new AbortController();

/** A video is asked for: what is still read of the one before holds up neither its saves nor its opening again. */
export function askForVideo(): IsLatest {
    leaving.abort();
    leaving = new AbortController();
    return videosAsked.begin();
}

/** The save chip counts a video's frames the server lacks: edited since the last save, or still being sent. */
export function showSaveState(videoId = clip.id): void {
    if (videoId === null) return;
    const frames = new Set(unsent.get(videoId)?.keys());
    if (videoId === clip.id) for (const index of inView.unsaved) frames.add(frameNumber(index));
    setEdits(videoKey(videoId), frames.size);
}

/** Whether the server means this object: by the track, the classes or the outline it names. */
function isNamed(copy: Annotation, { track_id: track, labels, points }: Record<string, unknown>): boolean {
    if (track !== undefined) return copy.track_id === track;
    if (Array.isArray(labels)) return labels.includes(copy.label);
    if (!Array.isArray(points)) return false;
    return copy.points?.length === points.length / 2
        && copy.points.every(({ x, y }, index) => Math.hypot(x - Number(points[index * 2]), y - Number(points[index * 2 + 1])) < 0.01);
}

/** The server refused a frame whole: for the objects it names, which the others wait for, or for all of them. */
function markFrame(videoId: number, frame: number, error: unknown, save: FrameSave): void {
    const context = error instanceof ApiError ? error.context : {};
    const named = save.filter(({ copy }) => isNamed(copy, context));
    if (typeof context.track_id === 'number' && typeof context.track_label === 'string') relabelTrack(context.track_id, context.track_label);
    const objects = (some: FrameSave): Annotation[] => some.map(({ object }) => object);
    markRefused(videoId, frame, reasonOf(error), objects(named.length ? named : save),
                named.length ? objects(save.filter((one) => !named.includes(one))) : []);
}

const reasonOf = (error: unknown): string => (error instanceof Error ? error.message : String(error));

/** Learn what the server has of a frame: false when somebody else wrote it. What this page had it do, and never heard of, is done here too. */
function catchUp(videoId: number, frame: number, now?: Theirs): boolean {
    const changes = renewVersion(videoId, frame, now);
    for (const change of changes ?? []) changeHere(videoId, change, new Set([frame]));
    return changes !== null;
}

/** Read again the tags of the frames that this page had the server change. Within a turn. */
export async function renewTags(videoId: number): Promise<void> {
    const outdated = outdatedFrames(videoId);
    if (!outdated.length) return;
    const byFrame = await api.videos.annotations(projectName, videoId);
    for (const frame of outdated) catchUp(videoId, frame, byFrame[frame]);
}

/**
 * Put these on a frame that is as this page last read or saved it. One that has another tag by now, and only what
 * this page itself put there, by a save whose answer was lost or a change of its tracks, is written over; with
 * anything else on it, the person is asked.
 */
async function put(videoId: number, frame: number, annotations: () => readonly Annotation[]): Promise<void> {
    if (outdatedFrames(videoId).includes(frame)) await renewTags(videoId);
    for (;;) {
        const sent = annotations();
        const contents = (): readonly Annotation[] => sent;
        try {
            const { etag } = await api.videos.saveFrameAnnotations(projectName, videoId, frame, sent, tagOf(videoId, frame), true);
            setVersion(videoId, frame, { etag, contents });
            return;
        } catch (error) {
            if (retryable(error)) maybeStored(videoId, frame, contents);
            if (!isStale(error)) throw error;
            const { [frame]: now } = await api.videos.annotations(projectName, videoId);
            // What is caught up with is as read from then on: the next one is somebody else's.
            if (catchUp(videoId, frame, now)) continue;
            ask(videoId, frame, now);
            throw error;
        }
    }
}

/** Send one frame, its drawn objects each with a track. One whose track is refused stays behind, marked; the others are sent. */
async function send(videoId: number, frame: number, save: FrameSave): Promise<void> {
    const behind = new Map<Annotation, unknown>();
    for (const { object, copy } of save) {
        if (copy.isPreannotation || copy.track_id != null) continue;
        try {
            copy.track_id = await trackOfSaved(videoId, object);
        } catch (error) {
            // One the server has would be deleted there by a save without it.
            if (retryable(error)) throw error;
            if (copy.id != null) {
                markRefused(videoId, frame, reasonOf(error), [object], save.map((one) => one.object).filter((other) => other !== object));
                throw error;
            }
            behind.set(object, error);
        }
    }
    await put(videoId, frame, () => save.filter(({ object }) => !behind.has(object)).map(({ copy }) => copy));
    const [refused] = behind.values();
    if (!refused) return;
    markRefused(videoId, frame, reasonOf(refused), [...behind.keys()]);
    throw refused;
}

/**
 * Save the frames edited since the last save, through the save chip; true
 * once the server has them. Sent as drafts, so the tracked boxes on those
 * frames stay proposals; accepting them is its own action. A failed save
 * keeps them, and its retry sends the last save made of each. One frame the
 * server refuses, or fails at, does not hold the others back. With `only`,
 * of the new ones these, by their index: what was refused before is not sent again.
 */
export function saveFrames(only?: readonly number[]): Promise<boolean> {
    const videoId = clip.id;
    if (videoId === null) return Promise.resolve(true);
    const frames = unsent.get(videoId) ?? new Map<number, FrameSave>();
    for (const index of takeUnsaved(only)) {
        frames.set(frameNumber(index), annotationsOn(index).map((object) => ({ object, copy: copyShapes([object])[0] })));
    }
    if (!frames.size) return Promise.resolve(true);
    unsent.set(videoId, frames);
    const isNew = new Set(only?.map(frameNumber));
    // A retry sends these as well.
    let leftOut = only ? [...refusedFrames(videoId).keys()].filter((frame) => !isNew.has(frame)) : [];
    return trackSave(videoKey(videoId), `Draft, ${plural(frames.size - leftOut.length, 'frame')}`, true, () => inTurn(videoId, async () => {
        const failed: unknown[] = [];
        const sent = [...frames].filter(([frame]) => !leftOut.includes(frame));
        leftOut = [];
        for (const [frame, save] of sent) {
            clearRefused(videoId, frame);
            dropQuestion(videoId, frame);
            try {
                await send(videoId, frame, save);
            } catch (error) {
                if (isUnheard(error)) throw error;
                failed.push(error);
                if (!retryable(error) && !isStale(error) && !refusedFrames(videoId).has(frame)) markFrame(videoId, frame, error, save);
                continue;
            }
            // Saved again meanwhile: the later save is still to be sent.
            if (frames.get(frame) === save) dropSave(videoId, frame);
        }
        showSaveState(videoId);
        // One that may pass first: it is tried again by itself, and what is asked, then what is refused, comes up then.
        if (failed.length) throw failed.find(retryable) ?? failed.find(isStale) ?? failed[0];
        // Refused before, and still not stored: the chip goes on saying so.
        const [left] = refusedFrames(videoId).values();
        if (left) throw new Error(left.reason);
    }));
}

/**
 * Read the open video's annotations. Frames with edits that are not stored yet stay as they are here. Of
 * those `asked` about the server's are taken instead, but for one edited since this was called.
 */
export async function readAnnotations(asked: ReadonlySet<number> = new Set()): Promise<void> {
    const videoId = clip.id;
    if (videoId === null) return;
    const { signal } = leaving;
    const moment = editsNow();
    await inTurn(videoId, async () => {
        const read = signal.aborted ? null : await Promise.all([
            api.videos.annotations(projectName, videoId, signal), api.videos.tracks(projectName, videoId, signal),
        ]).catch((error: unknown) => {
            if (signal.aborted) return null;
            throw error;
        });
        // Another video was opened meanwhile: this is not about its frames.
        if (!read || signal.aborted) return;
        const [byFrame, tracks] = read;
        setTracks(tracks);
        const isHeld = (index: number): boolean => isHolding() && index === inView.index;
        for (const [frame] of askedAbout(videoId)) {
            const index = indexOf(frame) ?? -1;
            if (!asked.has(frame) || editedAfter(index, moment) || isHeld(index)) continue;
            dropSave(videoId, frame);
            dropEdits(index);
            dropQuestion(videoId, frame);
        }
        const saves = unsent.get(videoId);
        const isEdited = (index: number): boolean => inView.unsaved.has(index) || isHeld(index);
        const all = clip.frames.map(({ frame_number: frame }, index) => {
            if (isEdited(index)) return annotationsOn(index);
            // Also when the video was only now opened again.
            const save = saves?.get(frame);
            if (save) return save.map(({ object }) => object);
            return showVersion(videoId, frame, byFrame[frame], isAsked(frameKey(videoId, frame)));
        });
        keepStacks((index) => isEdited(index) || saves?.has(frameNumber(index)) === true);
        setAll(all);
        // Tell the panel as well: its object may have been read again.
        if (selection.annotation && !inView.annotations.includes(selection.annotation)) select(null);
        showSaveState();
    });
}

/** The same of a video that is in view, where nothing else tells that it is read. */
export const reloadAnnotations = (asked?: ReadonlySet<number>): Promise<void> => saidIfLong(readAnnotations(asked));
