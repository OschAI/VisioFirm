/** The Import dialog, of the dashboard and of the image grid: files go up, and into the project it was opened for. */
import { api } from '../core/api.js';
import { plural, requireId, requireQuery } from '../core/dom.js';
import { latest, type IsLatest } from '../core/latest.js';
import type { ImportResult, RejectedFile } from '../core/types.js';
import { initModal } from '../ui/modal.js';
import { notify, notifyError, type Note, type NoteAction } from '../ui/tray.js';
import { createImporter, type ImportMedia } from './importZone.js';

export interface ImportInto {
    project: string;
    /** What the project is called: `project` is its folder. */
    title: string;
    media: ImportMedia;
    /** The files are in the project: read again what the page shows of it. */
    imported?: () => Promise<void>;
    /** The dialog is left with files imported, all of them or with a list of those that were not. */
    finished: (result: ImportResult) => void;
    /** What the note of an import that ended after its dialog was left offers. */
    action?: NoteAction;
}

export interface ImportDialog {
    open(into: ImportInto): void;
    isOpen(): boolean;
}

/** What of an import is new, in words: "3 images". */
export function addedText(result: ImportResult, media: ImportMedia): string {
    if (result.new_videos) return plural(result.new_videos, 'video');
    return plural(result.new_images, media === 'scenes' ? 'scene' : 'image');
}

/** The first reason in full, and how many more there are. */
function skippedText([first, ...others]: RejectedFile[]): string | undefined {
    if (!first) return undefined;
    const more = others.length ? ` And ${others.length.toLocaleString()} more.` : '';
    return `Not imported: ${first.filename}: ${first.reason}.${more}`;
}

/** `name` is the dialog's: its elements are `<name>-modal`, `<name>-form` and `<name>-zone`. */
export function importDialog(name: string): ImportDialog {
    const form = requireId<HTMLFormElement>(`${name}-form`);
    const submit = requireQuery<HTMLButtonElement>('button[type="submit"]', form);
    const importer = createImporter(requireId(`${name}-zone`), (ready) => { submit.disabled = !ready; });
    /** An answer for a dialog that was left is told in a note, not in the next one. */
    const opened = latest();
    let into: ImportInto | null = null;
    /** What was imported, while the list of what was not is read. */
    let result: ImportResult | null = null;
    /** The import that failed in the dialog open now: leaving it gives up the files, and trying again with them. */
    let failure: Note | null = null;

    const modal = initModal(requireId(`${name}-modal`), () => {
        opened.begin();
        failure?.close();
        failure = null;
        importer.reset();
        if (into && result) into.finished(result);
    });

    /** `isLatest`: whether the dialog it was sent from is still open. Tried again, it is that one's as before. */
    async function send(uploadId: string, target: ImportInto, isLatest: IsLatest): Promise<void> {
        try {
            const found = await api.projects.importUpload(target.project, { upload_id: uploadId });
            await target.imported?.();
            if (!isLatest()) {
                notify({ tone: found.rejected.length ? 'warn' : 'ok',
                    title: `Imported ${addedText(found, target.media)} into ${target.title}`,
                    body: skippedText(found.rejected),
                    actions: target.action ? [target.action] : undefined });
                return;
            }
            result = found;
            if (!found.rejected.length) {
                modal.close();
                return;
            }
            importer.showResult(addedText(found, target.media), found.rejected, found.advice);
            submit.textContent = 'Done';
            submit.disabled = false;
        } catch (error) {
            if (!isLatest()) {
                notifyError(`Import into ${target.title} failed`, error, { retry: () => void send(uploadId, target, isLatest) });
                return;
            }
            submit.textContent = 'Import';
            importer.giveBack(uploadId);
            failure = notifyError('Import failed', error, { retry: () => form.requestSubmit(submit) });
        }
    }

    form.addEventListener('submit', (event) => {
        event.preventDefault();
        if (result) {
            modal.close();
            return;
        }
        const uploadId = into && importer.take();
        if (!into || !uploadId) return; // the button is off until there is something to import
        // Its Retry would send again what goes now.
        failure?.close();
        submit.disabled = true;
        submit.textContent = 'Importing…';
        void send(uploadId, into, opened.watch());
    });

    return {
        open(next) {
            opened.begin();
            into = next;
            result = null;
            importer.reset();
            importer.setMedia(next.media);
            submit.textContent = 'Import';
            modal.open();
        },
        isOpen: modal.isOpen,
    };
}
