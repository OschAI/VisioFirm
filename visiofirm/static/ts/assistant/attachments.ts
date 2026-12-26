/**
 * Files dropped on the panel, or picked (files, a zip or a folder), go up
 * through the same chunked upload as the import dialog; the next message
 * carries the upload's id, so the model can create or extend a project from
 * it without ever receiving the files.
 */
import { api } from '../core/api.js';
import { errorText, h, plural } from '../core/dom.js';
import { uploadFiles } from '../core/upload.js';
import { iconButton, note, view } from './view.js';

export const ACCEPT = '.jpg,.jpeg,.png,.webp,.avif,.mp4,.mov,.avi,.mkv,.zip,.tar,.json,.txt,.yaml,.yml';

interface Attachment {
    uploadId: string | null;
    files: number;
}

let attached: Attachment | null = null;
let uploading = false;
export const isUploading = (): boolean => uploading;

/** Send files up now; the next message carries them. More files join the same upload. */
export async function attach(files: File[]): Promise<void> {
    if (!files.length || uploading) return;
    const { uploadId, files: before } = attached ?? { uploadId: null, files: 0 };
    uploading = true;
    show('Uploading…');
    try {
        const outcome = await uploadFiles(files, {
            uploadId,
            signal: new AbortController().signal,
            onProgress: (p) => show(`Uploading ${p.filesDone} of ${plural(p.filesTotal, 'file')}…`),
        });
        attached = { uploadId: outcome.uploadId, files: before + outcome.stored };
        const skipped = outcome.rejected.length + outcome.failed.length;
        if (skipped) note(`${plural(skipped, 'file')} could not be attached.`, 'error');
    } catch (error) {
        note(errorText(error), 'error');
    }
    uploading = false;
    show();
    view.input.focus();
}

function show(progress?: string): void {
    const files = attached?.files ?? 0;
    view.attachment.hidden = !files && !progress;
    view.attachment.replaceChildren(
        h('i', { class: 'fa-solid fa-paperclip' }),
        progress ?? `${plural(files, 'file')} attached`,
        ...(progress ? [] : [iconButton('Remove the files', 'fa-xmark', () => void detach())]),
    );
}

async function detach(): Promise<void> {
    const uploadId = takeAttachment()?.uploadId;
    if (uploadId) await api.uploads.discard(uploadId).catch((): undefined => undefined);
}

/** The files for the message sent now: those attached from here on are for the next. */
export function takeAttachment(): Attachment | null {
    const taken = attached;
    attached = null;
    show();
    return taken;
}

/** The message was not sent: its files wait for the next, unless others do by now. */
export function returnAttachment(taken: Attachment | null): void {
    if (attached || uploading) return;
    attached = taken;
    show();
}
