/** Saves the frames that are edited by itself, as drafts, those of the open video in one go. */
import { preferences } from '../core/preferences.js';
import { saveByItself } from '../editor/shared/autosave.js';
import { isAsked } from '../editor/shared/conflict.js';
import { isOnItsWay, onSaved } from '../editor/shared/saves.js';
import { isHolding } from './letGo.js';
import { frameKey, saveFrames, videoKey } from './saving.js';
import { clip, frameNumber } from './state/clip.js';
import { inView, onEdited } from './state/frames.js';
import { askedAbout } from './state/versions.js';

/**
 * The frames edited since the last save, by their index, but for those that only the person can save: an approved
 * one, and one where it is asked whose changes stay. While a save was refused for somebody else's, that is asked first.
 */
function due(): number[] {
    const videoId = clip.id;
    if (videoId === null || !preferences.autosave || askedAbout(videoId).length) return [];
    return [...inView.unsaved].filter((index) => !clip.frames[index]?.reviewed && !isAsked(frameKey(videoId, frameNumber(index))));
}

/** Save them now. */
export function keepFrames(): void {
    const frames = due();
    if (frames.length) void saveFrames(frames);
}

export function initAutosave(): void {
    const soon = saveByItself({
        isDue: () => due().length > 0,
        isBusy: () => isHolding() || (clip.id !== null && isOnItsWay(videoKey(clip.id))),
        save: keepFrames,
    });
    onEdited(soon);
    onSaved(soon);
}
