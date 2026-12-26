/**
 * The assistant changed annotations on the server: frames not edited here show them, and are saved from there on.
 * What it tracks in the background is followed as if it was started here.
 */
import { notifyError } from '../ui/tray.js';
import { reloadAnnotations } from './saving.js';
import { followEarlierRuns } from './tracking.js';

/** A run changes many frames in a row. */
const SETTLED_MS = 500;

export function watchAssistantChanges(): void {
    let pending: number | undefined;
    const read = (): void => void followEarlierRuns().then(() => reloadAnnotations()).catch((error: unknown) => {
        notifyError('Could not show what the assistant changed', error, { retry: read });
    });
    window.addEventListener('vf:annotations-changed', () => {
        window.clearTimeout(pending);
        pending = window.setTimeout(read, SETTLED_MS);
    });
}
