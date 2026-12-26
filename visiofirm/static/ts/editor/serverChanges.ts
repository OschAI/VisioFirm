/** What changed on the server while the image is open here: by the assistant, or by someone's save. */
import { reloadImages } from '../project/browser/source.js';
import { notify, notifyError, type Note } from '../ui/tray.js';
import { mergeServerCopy, reloadCurrentImage } from './imageLoading.js';
import { sayMerged, whoseStays, type Conflict, type Refused } from './shared/conflict.js';
import { unsavedEdits } from './shared/saves.js';
import { inView } from './state/image.js';
import { filenameOf } from './state/page.js';
import { expectEtag } from './tabs.js';

/**
 * The assistant panel changed the project on the server. The open image keeps
 * its local copy (it may hold unsaved edits), so offer a reload rather than
 * overwrite it. What it started in the background is followed by
 * `followJobs`, for what comes of it later.
 */
export function watchAssistantChanges(followJobs: () => Promise<void>): void {
    let notice: Note | null = null;
    let pending: number | undefined;
    window.addEventListener('vf:annotations-changed', () => {
        // The browser shows each image's status: re-read it, once per burst
        // of changes (a run touches many images in a row).
        window.clearTimeout(pending);
        pending = window.setTimeout((): void => {
            // The jobs first: one that has ended by then is in what is read after.
            void followJobs().finally(() => void reloadImages());
        }, 500);
        if (!inView.url || notice?.element.isConnected) return;
        notice = notify({
            tone: 'info',
            title: 'The assistant changed this project',
            body: unsavedEdits(inView.editKey) ? 'Your copy of this image has unsaved edits.' : 'This image may be part of that.',
            actions: [
                { label: 'Reload', primary: true, run: (): void => { void reloadCurrentImage(); } },
                {
                    label: 'Keep mine',
                    run: (): void => void notify({ tone: 'ok', title: 'Your copy is kept', body: 'If the assistant changed this image, the next save asks whose stays.' }),
                },
            ],
        });
    });
}

/** An answer that takes no longer is not worth a word. */
const PATIENCE_MS = 300;
/** The items whose question is being answered by a merge. */
const merging = new Set<string>();

/** Take what they did in beside the edits here. Until theirs are read the question stays, and is there again when they did not come. */
async function merge(key: string): Promise<void> {
    if (merging.has(key)) return;
    merging.add(key);
    let waits: Note | undefined;
    const timer = window.setTimeout(() => {
        waits = notify({ tone: 'info', stays: true, title: `Reading what they saved in ${filenameOf(key)}`, body: 'Your edits stay as they are meanwhile.' });
    }, PATIENCE_MS);
    try {
        sayMerged(await mergeServerCopy(key), 'image', 'Check the image. Undo takes the merge back.');
    } catch (error) {
        notifyError('Could not read their save', error);
    } finally {
        window.clearTimeout(timer);
        waits?.close();
        merging.delete(key);
    }
}

/**
 * A save refused because someone saved the image since it was read: take
 * what they did in beside the edits here, or write over theirs, though not
 * over what comes after the question.
 */
export function settleConflict(key: string, refused: Refused): Conflict {
    return { actions: whoseStays(refused, { expect: (tag) => expectEtag(filenameOf(key), tag), merge: () => void merge(key) }) };
}
