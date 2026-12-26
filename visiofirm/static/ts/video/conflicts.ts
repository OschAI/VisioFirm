/** Frames edited here that someone else changed as well: which of them, and whose stay. */
import { copyShapes } from '../core/annotypes/identity.js';
import { plural } from '../core/dom.js';
import { askAndTurn, askWhose, sayMerged, whoseStays, type Conflict, type Refused } from '../editor/shared/conflict.js';
import { mergeObjects, type Merged, type Side } from '../editor/shared/merging.js';
import { forgetFailure } from '../editor/shared/saves.js';
import { notifyError } from '../ui/tray.js';
import { replaceOn } from './edits.js';
import { isVideoReady, openFrame, videoName } from './loading.js';
import { frameKey, reloadAnnotations, showSaveState, videoKey } from './saving.js';
import { clip, frameNumber, indexOf } from './state/clip.js';
import { annotationsOn, inView } from './state/frames.js';
import { dropSave, hasUnsent } from './state/unsent.js';
import { askedAbout, baseOf, dropQuestion, heldVersion, holdVersion, setVersion, type Question } from './state/versions.js';

/** What a note about a video's saves calls it: the frames asked about, when there are any. */
export function savedName(videoId: number): string {
    const [first, ...others] = askedAbout(videoId);
    if (!first) return videoName(videoId);
    return `${others.length ? `${plural(others.length + 1, 'frame')}, the first ${first[0]},` : `frame ${first[0]}`} of ${videoName(videoId)}`;
}

/** Let go of the edits of these frames, once the server's are here; not of those edited again meanwhile. */
async function takeTheirs(videoId: number, asked: ReadonlySet<number>, retry: () => void): Promise<void> {
    if (clip.id === videoId) {
        try {
            await reloadAnnotations(asked);
        } catch (error) {
            notifyError('Could not read their save', error);
            return;
        }
    }
    // It is read when it is opened.
    if (clip.id !== videoId) {
        for (const [frame, theirs] of askedAbout(videoId)) {
            if (!asked.has(frame)) continue;
            dropSave(videoId, frame);
            setVersion(videoId, frame, theirs);
            dropQuestion(videoId, frame);
        }
    }
    if (hasUnsent(videoId)) {
        retry();
        return;
    }
    forgetFailure(videoKey(videoId));
    showSaveState(videoId);
}

/** Where both decided, what one of the two did there, with the frame open to see it. */
async function keepOne(videoId: number, frame: number, merged: Merged, side: Side): Promise<boolean> {
    await openFrame(videoId, frame);
    const index = indexOf(frame);
    if (clip.id !== videoId || !isVideoReady() || index === undefined) return false;
    replaceOn(index, merged.keep(side, annotationsOn(index)));
    return true;
}

/**
 * Make one of what they did on these frames and what was done here; what both decided, each otherwise, is asked
 * about. The frames are to be looked at.
 */
async function mergeFrames(videoId: number, asked: ReadonlyArray<[number, Question]>, retry: () => void): Promise<void> {
    const [first] = asked;
    if (!first) return;
    if (clip.id !== videoId) await openFrame(videoId, first[0]);
    // It did not open, or another was asked for meanwhile: the question stays.
    if (clip.id !== videoId || !isVideoReady()) return;
    const sum = { taken: 0, gone: 0 };
    for (const [frame, theirs] of asked) {
        const index = indexOf(frame);
        if (index === undefined) continue;
        const there = [...theirs.contents()];
        const merged = mergeObjects(annotationsOn(index), baseOf(videoId, frame), there);
        const read = copyShapes(there);
        const before = heldVersion(videoId, frame);
        dropSave(videoId, frame);
        setVersion(videoId, frame, { etag: theirs.etag, contents: () => read });
        dropQuestion(videoId, frame);
        replaceOn(index, merged.annotations, askAndTurn(
            before, () => heldVersion(videoId, frame), (version) => holdVersion(videoId, frame, version),
            () => askWhose(merged, frameKey(videoId, frame), `frame ${frame} of ${videoName(videoId)}`, (side) => keepOne(videoId, frame, merged, side)),
        ));
        sum.taken += merged.taken;
        sum.gone += merged.gone;
    }
    if (hasUnsent(videoId)) retry();
    else forgetFailure(videoKey(videoId));
    showSaveState(videoId);
    await openFrame(videoId, first[0]);
    sayMerged(sum, 'video', 'Check the frame. Undo takes the merge back.');
}

/** What the note about such a save asks. */
export function settleFrames(videoId: number, refused: Refused): Conflict {
    const asked = askedAbout(videoId);
    const [first] = asked;
    const actions = whoseStays(refused, {
        // The tag of each frame, and what it had: the note is about them all.
        expect: () => { for (const [frame, theirs] of asked) setVersion(videoId, frame, theirs); },
        ...(asked.length ? { merge: () => void mergeFrames(videoId, asked, refused.retry) } : {}),
        takeTheirs: () => void takeTheirs(videoId, new Set(asked.map(([frame]) => frame)), refused.retry),
    });
    if (first && (clip.id !== videoId || frameNumber(inView.index) !== first[0])) {
        actions.push({ label: `Go to frame ${first[0]}`, keep: true, run: () => void openFrame(videoId, first[0]) });
    }
    const [by, ...others] = new Set(asked.map(([, question]) => question.by));
    return { by: by && !others.length ? by : 'someone', actions };
}
