/**
 * Whole tracks on the server, each change in one request: it is made on every frame or on none, also when the
 * page is closed right after. Once it is answered, the page's own copies follow.
 */
import { copyShapes } from '../core/annotypes/identity.js';
import { api } from '../core/api.js';
import type { FrameContents, FrameTags, TrackChanged, TrackPutBack } from '../core/api/videos.js';
import type { Annotation, VideoTrack } from '../core/types.js';
import { changeHere } from './changes.js';
import { renewTags } from './saving.js';
import { changeInPlace, type Change } from './state/change.js';
import { clip, frameNumber, indexOf } from './state/clip.js';
import { annotationsChanged, annotationsOn, inView, markEdited } from './state/frames.js';
import { projectName } from './state/page.js';
import { select, selection } from './state/selection.js';
import { takeTracks } from './state/tracks.js';
import { dropSave, isStored } from './state/unsent.js';
import { setVersion, storedHere, tagOf } from './state/versions.js';
import { inTurn, saidIfLong } from './turns.js';

const isOn = (tracks: readonly number[]) => ({ track_id: id }: Annotation): boolean => id != null && tracks.includes(id);

/** The tags of the frames that these tracks are on, here or, where an edit is not saved yet, maybe on the server. */
function tagsOf(videoId: number, tracks: readonly number[]): FrameTags {
    const tags: Record<string, string> = {};
    for (const [index, annotations] of inView.all.entries()) {
        const frame = frameNumber(index);
        if (inView.unsaved.has(index) || !isStored(videoId, frame) || annotations.some(isOn(tracks))) tags[frame] = tagOf(videoId, frame);
    }
    return tags;
}

/** Ask for a change of these tracks, under the tags of their frames; null when another video is open by then. */
export function askWhole<T>(videoId: number, tracks: readonly number[], request: (etags: FrameTags) => Promise<T>): Promise<T | null> {
    return saidIfLong(inTurn(videoId, async () => {
        if (clip.id !== videoId) return null;
        await renewTags(videoId);
        return clip.id === videoId ? request(tagsOf(videoId, tracks)) : null;
    }));
}

/** The same, and do here what the answer says; `gone` is the track that it leaves nothing of. */
export function changeWhole(
    videoId: number, tracks: readonly number[], request: (etags: FrameTags) => Promise<TrackChanged>,
    changeOf: (answer: TrackChanged) => Change, gone: readonly number[] = [],
): Promise<TrackChanged | null> {
    return askWhole(videoId, tracks, async (etags) => {
        const answer = await request(etags);
        const change = changeOf(answer);
        storedHere(videoId, change, answer.etags);
        changeHere(videoId, change, new Set(Object.keys(answer.etags).map(Number)), !change.to);
        if (clip.id !== videoId) return answer;
        takeTracks(answer.track ? [answer.track] : [], gone);
        if (selection.annotation && !inView.annotations.includes(selection.annotation)) select(null);
        return answer;
    });
}

/** What to make of a frame's annotations, in place. */
export type Edit = (annotations: Annotation[]) => void;

/**
 * Edit these frames, by their number, and the tracks they are on, in one save. Gives the tracks as they are now, by
 * the number they were sent with.
 */
export function putBack(
    videoId: number, edits: ReadonlyMap<number, Edit>, tracks: readonly TrackPutBack[],
): Promise<ReadonlyMap<number, VideoTrack> | null> {
    return askWhole(videoId, [], async () => {
        const sent = new Map<number, FrameContents & { annotations: Annotation[] }>();
        for (const [frame, edit] of edits) {
            const annotations = copyShapes(annotationsOn(indexOf(frame) ?? -1));
            edit(annotations);
            sent.set(frame, { annotations, etag: tagOf(videoId, frame) });
        }
        const answer = await api.videos.saveFrames(projectName, videoId, sent, tracks);
        // It is read when it is opened again.
        if (clip.id !== videoId) return null;
        const now = new Map(tracks.flatMap(({ id }) => {
            const track = answer.tracks[id];
            return track ? [[id, track] as const] : [];
        }));
        const renumber: Change = {
            of: ({ track_id: id }) => id != null && now.has(id),
            to: (annotation) => { annotation.track_id = now.get(annotation.track_id ?? 0)?.id; },
        };
        for (const [frame, edit] of edits) {
            const { annotations } = sent.get(frame) ?? { annotations: [] };
            changeInPlace(annotations, renumber);
            setVersion(videoId, frame, { etag: answer.etags[frame] ?? '', contents: () => annotations });
            const index = indexOf(frame) ?? -1;
            edit(annotationsOn(index));
            if (isStored(videoId, frame)) continue;
            // Edited meanwhile, and a save of that is waiting: it is to have this as well.
            dropSave(videoId, frame);
            markEdited(index);
        }
        changeHere(videoId, renumber, null);
        takeTracks([...now.values()]);
        annotationsChanged();
        return now;
    });
}
