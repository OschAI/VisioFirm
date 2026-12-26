/** When an editor saves by itself: about a second after the last edit, and when its page is left. */

const AFTER_MS = 1000;
/** Someone who draws without a pause is saved this often all the same. */
const AT_LATEST_MS = 10_000;

export interface Autosaved {
    /** There are edits that no save was made of. */
    isDue: () => boolean;
    /** The save waits: for the one on its way, or for an answer. Say `soon` once that is over. */
    isBusy: () => boolean;
    save: () => void;
}

/** Whoever edits, or ends what a save waited for, says so by calling what this gives. */
export function saveByItself({ isDue, isBusy, save }: Autosaved): () => void {
    let timer = 0;
    /** When the first of the edits not sent yet was made; 0 for none. */
    let since = 0;
    /** A button is down: what is being dragged is saved once it is let go of. */
    let isPressed = false;

    const saveIfIdle = (): void => {
        if (isPressed || isBusy()) return;
        since = 0;
        save();
    };
    const soon = (): void => {
        window.clearTimeout(timer);
        if (!isDue()) {
            since = 0;
            return;
        }
        since ||= Date.now();
        timer = window.setTimeout(saveIfIdle, Math.max(0, Math.min(AFTER_MS, since + AT_LATEST_MS - Date.now())));
    };
    window.addEventListener('pointerdown', () => { isPressed = true; }, true);
    for (const ends of ['pointerup', 'pointercancel', 'blur']) {
        window.addEventListener(ends, () => {
            isPressed = false;
            soon();
        }, true);
    }
    document.addEventListener('visibilitychange', () => { if (document.hidden) save(); });
    return soon;
}
