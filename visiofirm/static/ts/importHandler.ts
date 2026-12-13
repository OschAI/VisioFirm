import { api } from './api.js';
import { uploadFiles, type UploadProgress } from './chunkedUpload.js';
import { plural, query } from './dom.js';
import type { RejectedFile } from './types.js';

/**
 * The import drop zone (templates/_import_zone.html).
 *
 * Files start uploading as soon as they are dropped or picked, with one
 * progress bar for the lot. Dropping more adds them to the same upload. The
 * dialog that owns the zone is told when the upload is ready to submit.
 */

export type ImportMedia = 'images' | 'videos';

const FORMATS: Record<ImportMedia, { accept: string[]; label: string }> = {
    images: {
        accept: ['.jpg', '.jpeg', '.png', '.webp', '.avif', '.zip', '.tar', '.json', '.txt', '.yaml', '.yml'],
        label: 'JPG, PNG, WebP, AVIF · ZIP or TAR archives · COCO or YOLO annotation files',
    },
    videos: {
        accept: ['.mp4', '.mov', '.avi', '.mkv', '.zip', '.tar'],
        label: 'MP4, MOV, AVI, MKV · ZIP or TAR archives',
    },
};

/** How many skipped files are listed by name; the rest are counted. */
const LISTED_REJECTIONS = 200;

export interface Importer {
    /** The upload to create or extend a project with; set once files are up. */
    readonly uploadId: string | null;
    setMedia(media: ImportMedia): void;
    /** Report what the server imported, after the dialog submitted the upload. */
    showResult(added: number, noun: string, rejected: RejectedFile[]): void;
    /** Stop any transfer, discard the upload on the server and empty the zone. */
    reset(): void;
}

function formatBytes(bytes: number): string {
    if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
    if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
    return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

function readEntries(reader: FileSystemDirectoryReader): Promise<FileSystemEntry[]> {
    return new Promise((resolve, reject) => reader.readEntries(resolve, reject));
}

/** Every file under a dropped entry; `readEntries` answers in pages until it answers empty. */
async function filesUnder(entry: FileSystemEntry): Promise<File[]> {
    if (entry.isFile) {
        const fileEntry = entry as FileSystemFileEntry;
        return [await new Promise<File>((resolve, reject) => fileEntry.file(resolve, reject))];
    }
    if (!entry.isDirectory) return [];
    const reader = (entry as FileSystemDirectoryEntry).createReader();
    const files: File[] = [];
    for (let page = await readEntries(reader); page.length; page = await readEntries(reader)) {
        for (const child of page) files.push(...await filesUnder(child));
    }
    return files;
}

/** The files of a drop, folders walked. */
export async function droppedFiles(transfer: DataTransfer): Promise<File[]> {
    const entries = Array.from(transfer.items)
        .map((item) => item.webkitGetAsEntry())
        .filter((entry): entry is FileSystemEntry => entry !== null);
    if (!entries.length) return Array.from(transfer.files);
    return (await Promise.all(entries.map(filesUnder))).flat();
}

export function createImporter(root: HTMLElement, onReady: (ready: boolean) => void): Importer {
    const zone = query('.drop-zone', root);
    const filesInput = query<HTMLInputElement>('[data-files]', root);
    const folderInput = query<HTMLInputElement>('[data-folder]', root);
    const panel = query('.vf-upload', root);
    const label = query('[data-label]', root);
    const bytes = query('[data-bytes]', root);
    const bar = query('[data-bar]', root);
    const note = query('[data-note]', root);
    const retryBtn = query<HTMLButtonElement>('[data-retry]', root);
    const cancelBtn = query<HTMLButtonElement>('[data-cancel]', root);
    const rejectedBox = query<HTMLDetailsElement>('.vf-upload__rejected', root);
    const rejectedTitle = query('[data-rejected-title]', root);
    const rejectedList = query('[data-rejected-list]', root);

    let media: ImportMedia = 'images';
    let uploadId: string | null = null;
    let controller: AbortController | null = null;
    let stored = 0;
    let storedBytes = 0;
    let rejected: RejectedFile[] = [];
    let failed: File[] = [];
    const names = new Set<string>();

    function showRejected(): void {
        rejectedBox.hidden = rejected.length === 0;
        rejectedTitle.textContent = `${plural(rejected.length, 'file')} skipped`;
        rejectedList.replaceChildren(...rejected.slice(0, LISTED_REJECTIONS).map(({ filename, reason }) => {
            const item = document.createElement('li');
            const name = document.createElement('strong');
            name.textContent = filename;
            item.append(name, ` — ${reason}`);
            return item;
        }));
        if (rejected.length > LISTED_REJECTIONS) {
            const more = document.createElement('li');
            more.textContent = `…and ${(rejected.length - LISTED_REJECTIONS).toLocaleString()} more`;
            rejectedList.append(more);
        }
    }

    function showProgress({ filesDone, filesTotal, bytesDone, bytesTotal }: UploadProgress): void {
        label.textContent = `Uploading ${filesDone.toLocaleString()} of ${plural(filesTotal, 'file')}`;
        bytes.textContent = `${formatBytes(bytesDone)} of ${formatBytes(bytesTotal)}`;
        bar.style.width = `${bytesTotal ? (100 * bytesDone) / bytesTotal : 100}%`;
    }

    function showSettled(): void {
        root.classList.remove('is-busy');
        label.textContent = stored ? `${plural(stored, 'file')} ready to import` : 'Nothing to import yet';
        bytes.textContent = stored ? formatBytes(storedBytes) : '';
        bar.style.width = '100%';
        bar.parentElement.classList.toggle('is-done', failed.length === 0);
        note.textContent = failed.length ? `${plural(failed.length, 'file')} could not be sent.` : '';
        retryBtn.hidden = failed.length === 0;
        cancelBtn.textContent = 'Clear';
        showRejected();
        onReady(stored > 0);
    }

    async function send(files: File[]): Promise<void> {
        controller = new AbortController();
        root.classList.add('is-busy');
        panel.hidden = false;
        bar.parentElement.classList.remove('is-done');
        note.textContent = '';
        retryBtn.hidden = true;
        cancelBtn.textContent = 'Cancel';
        onReady(false);
        try {
            const outcome = await uploadFiles(files, {
                uploadId, signal: controller.signal, onProgress: showProgress,
            });
            uploadId = outcome.uploadId;
            stored += outcome.stored;
            storedBytes += files
                .filter((file) => !outcome.failed.includes(file))
                .reduce((sum, file) => sum + file.size, 0);
            rejected.push(...outcome.rejected);
            failed = outcome.failed;
            showSettled();
        } catch (error) {
            if (controller?.signal.aborted) return;
            failed = files;
            showSettled();
            note.textContent = `Upload failed: ${error instanceof Error ? error.message : String(error)}`;
        } finally {
            controller = null;
        }
    }

    /** Keep what this import can use; explain the rest. Hidden files are skipped silently. */
    function accept(files: File[]): void {
        if (controller) return;
        const extensions = FORMATS[media].accept;
        const wanted: File[] = [];
        for (const file of files) {
            if (file.name.startsWith('.')) continue;
            const dot = file.name.lastIndexOf('.');
            const extension = dot > 0 ? file.name.slice(dot).toLowerCase() : '';
            if (!extensions.includes(extension)) {
                rejected.push({ filename: file.name, reason: 'unsupported file type' });
            } else if (names.has(file.name)) {
                rejected.push({ filename: file.name, reason: 'another file in this import has the same name' });
            } else {
                names.add(file.name);
                wanted.push(file);
            }
        }
        if (wanted.length) {
            void send(wanted);
        } else {
            panel.hidden = false;
            showSettled();
        }
    }

    function reset(): void {
        controller?.abort();
        controller = null;
        if (uploadId) api.uploads.discard(uploadId).catch(() => {});
        uploadId = null;
        stored = 0;
        storedBytes = 0;
        rejected = [];
        failed = [];
        names.clear();
        panel.hidden = true;
        cancelBtn.hidden = false;
        root.classList.remove('is-busy');
        onReady(false);
    }

    zone.addEventListener('click', () => filesInput.click());
    zone.addEventListener('keydown', (event) => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        filesInput.click();
    });
    query('[data-pick-folder]', root).addEventListener('click', (event) => {
        event.stopPropagation();
        folderInput.click();
    });
    for (const input of [filesInput, folderInput]) {
        input.addEventListener('change', () => {
            accept(Array.from(input.files));
            input.value = '';
        });
    }
    zone.addEventListener('dragover', (event) => {
        event.preventDefault();
        zone.classList.add('dragover');
    });
    zone.addEventListener('dragleave', () => zone.classList.remove('dragover'));
    zone.addEventListener('drop', async (event) => {
        event.preventDefault();
        zone.classList.remove('dragover');
        accept(await droppedFiles(event.dataTransfer));
    });
    retryBtn.addEventListener('click', () => {
        const again = failed;
        failed = [];
        void send(again);
    });
    cancelBtn.addEventListener('click', reset);

    const importer: Importer = {
        get uploadId() { return uploadId; },
        setMedia(next: ImportMedia) {
            media = next;
            query('[data-media]', root).textContent = next;
            query('[data-formats]', root).textContent = FORMATS[next].label;
            filesInput.accept = FORMATS[next].accept.join(',');
        },
        showResult(added: number, noun: string, serverRejected: RejectedFile[]) {
            panel.hidden = false;
            label.textContent = `Added ${plural(added, noun)}`;
            bytes.textContent = '';
            note.textContent = '';
            retryBtn.hidden = true;
            cancelBtn.hidden = true;
            rejected.push(...serverRejected);
            showRejected();
        },
        reset,
    };
    importer.setMedia('images');
    return importer;
}
