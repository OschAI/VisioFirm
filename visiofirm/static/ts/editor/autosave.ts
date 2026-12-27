/** Saves what is edited on an image by itself, as a draft: the person's own Save, pressed for them. Nothing is approved or submitted by it. */
import { preferences } from '../core/preferences.js';
import { saveImageFields } from './panels/fields.js';
import { saveByItself } from './shared/autosave.js';
import { isAsked } from './shared/conflict.js';
import { isInConflict, isOnItsWay, isUnsent, onEdited, onSaved } from './shared/saves.js';
import { inView } from './state/image.js';
import { isFinished, saveDraft } from './tabs.js';

/** Save the edits of the image in view now, and of its fields, but for those that only the person can save. */
export function keepDraft(): void {
    saveImageFields();
    const key = inView.editKey;
    if (key && preferences.autosave && isUnsent(key) && !isInConflict(key) && !isFinished()) void saveDraft();
}

export function initAutosave(): void {
    const soon = saveByItself({
        isDue: () => isUnsent(inView.editKey),
        isBusy: () => isOnItsWay(inView.editKey) || isAsked(inView.editKey),
        save: keepDraft,
    });
    for (const hear of [onEdited, onSaved]) hear((key) => { if (key === inView.editKey) soon(); });
}
