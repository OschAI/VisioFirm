/** How far an upload is, under its drop zone: the bar, what could not be sent, what was skipped and why. */
import { formatBytes, h, plural, requireQuery } from '../core/dom.js';
import type { UploadProgress } from '../core/upload.js';
import type { RejectedFile } from '../core/types.js';

/** How many skipped files are listed by name; the rest are counted. */
const LISTED_REJECTIONS = 200;

interface Settled {
    stored: number;
    storedBytes: number;
    /** Files that could not be sent. */
    failed: number;
    rejected: readonly RejectedFile[];
}

/** `root` is the whole zone (templates/_import_zone.html), which takes no files while one of its uploads or imports runs. */
export function uploadPanel(root: HTMLElement) {
    const panel = requireQuery('.vf-upload', root);
    const label = requireQuery('[data-label]', root);
    const bytes = requireQuery('[data-bytes]', root);
    const track = requireQuery('.vf-progress', root);
    const bar = requireQuery('[data-bar]', root);
    const note = requireQuery('[data-note]', root);
    const retry = requireQuery<HTMLButtonElement>('[data-retry]', root);
    const cancel = requireQuery<HTMLButtonElement>('[data-cancel]', root);
    const skipped = requireQuery('.vf-upload__rejected', root);
    const setBusy = (busy: boolean): void => { root.classList.toggle('is-busy', busy); };

    function showRejected(rejected: readonly RejectedFile[]): void {
        const more = rejected.length - LISTED_REJECTIONS;
        skipped.hidden = !rejected.length;
        requireQuery('[data-rejected-title]', skipped).textContent = `${plural(rejected.length, 'file')} skipped`;
        requireQuery('[data-rejected-list]', skipped).replaceChildren(
            ...rejected.slice(0, LISTED_REJECTIONS).map(({ filename, reason }) => h('li', {}, h('strong', {}, filename), ` — ${reason}`)),
            ...(more > 0 ? [h('li', {}, `…and ${more.toLocaleString()} more`)] : []));
    }

    return {
        retry,
        cancel,
        note: (text: string): void => { note.textContent = text; },
        showStarted(): void {
            setBusy(true);
            panel.hidden = false;
            track.classList.remove('is-done');
            note.textContent = '';
            retry.hidden = true;
            cancel.textContent = 'Cancel';
        },
        showProgress({ filesDone, filesTotal, bytesDone, bytesTotal }: UploadProgress): void {
            label.textContent = `Uploading ${filesDone.toLocaleString()} of ${plural(filesTotal, 'file')}`;
            bytes.textContent = `${formatBytes(bytesDone)} of ${formatBytes(bytesTotal)}`;
            bar.style.width = `${bytesTotal ? (100 * bytesDone) / bytesTotal : 100}%`;
        },
        showSettled({ stored, storedBytes, failed, rejected }: Settled): void {
            setBusy(false);
            panel.hidden = false;
            label.textContent = stored ? `${plural(stored, 'file')} ready to import` : 'Nothing to import yet';
            bytes.textContent = stored ? formatBytes(storedBytes) : '';
            bar.style.width = '100%';
            track.classList.toggle('is-done', !failed);
            note.textContent = failed ? `${plural(failed, 'file')} could not be sent.` : '';
            retry.hidden = !failed;
            cancel.textContent = 'Clear';
            showRejected(rejected);
        },
        /** An import has the files: nothing joins them, and they are not cleared away. */
        setTaken(taken: boolean): void {
            setBusy(taken);
            cancel.hidden = taken;
        },
        showResult(added: string, rejected: readonly RejectedFile[], advice?: string | null): void {
            label.textContent = `Added ${added}`;
            bytes.textContent = '';
            note.textContent = advice ?? '';
            showRejected(rejected);
        },
        clear(): void {
            panel.hidden = true;
            cancel.hidden = false;
            setBusy(false);
        },
    };
}
