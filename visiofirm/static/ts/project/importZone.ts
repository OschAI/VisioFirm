import { api } from '../core/api.js';
import { uploadFiles } from '../core/upload.js';
import { errorText, requireQuery } from '../core/dom.js';
import type { RejectedFile } from '../core/types.js';
import { bindFileDrop } from '../ui/fileDrop.js';
import { uploadPanel } from './uploadPanel.js';

/**
 * The import drop zone (templates/_import_zone.html).
 *
 * Files start uploading as soon as they are dropped or picked, with one
 * progress bar for the lot. Dropping more adds them to the same upload. The
 * dialog that owns the zone is told when the upload is ready to submit.
 */

export type ImportMedia = 'images' | 'videos' | 'scenes';

const FORMATS: Record<ImportMedia, { accept: string[]; label: string }> = {
    images: {
        accept: ['.jpg', '.jpeg', '.png', '.webp', '.avif', '.zip', '.tar', '.json', '.txt', '.yaml', '.yml'],
        label: 'JPG, PNG, WebP, AVIF · ZIP or TAR archives · COCO or YOLO annotation files',
    },
    videos: {
        accept: ['.mp4', '.mov', '.avi', '.mkv', '.zip', '.tar'],
        label: 'MP4, MOV, AVI, MKV · ZIP or TAR archives',
    },
    scenes: {
        accept: ['.ply', '.pcd', '.las', '.laz', '.obj', '.glb', '.gltf', '.stl', '.zip', '.tar'],
        label: 'PLY, PCD, LAS, LAZ, OBJ, GLB, glTF, STL · ZIP or TAR archives',
    },
};

export interface Importer {
    /** The upload to create or extend a project with; set once files are up. */
    readonly uploadId: string | null;
    setMedia(media: ImportMedia): void;
    /** The upload, for an import that starts now: it is no longer the zone's to discard, and no files join it. */
    take(): string | null;
    /** The import failed: the upload waits here for another try. */
    giveBack(uploadId: string): void;
    /** Report what the server imported, such as "3 images", and what it did not. */
    showResult(added: string, rejected: RejectedFile[], advice?: string | null): void;
    /** Stop any transfer, discard the upload on the server and empty the zone. */
    reset(): void;
}

export function createImporter(root: HTMLElement, onReady: (ready: boolean) => void): Importer {
    const zone = requireQuery('.drop-zone', root);
    const filesInput = requireQuery<HTMLInputElement>('[data-files]', root);
    const folderInput = requireQuery<HTMLInputElement>('[data-folder]', root);
    const panel = uploadPanel(root);

    let media: ImportMedia = 'images';
    let uploadId: string | null = null;
    /** The transfer that runs, or null. */
    let controller: AbortController | null = null;
    /** An import has taken the upload. */
    let taken = false;
    let stored = 0;
    let storedBytes = 0;
    let rejected: RejectedFile[] = [];
    let failed: File[] = [];
    const names = new Set<string>();

    const settle = (): void => {
        panel.showSettled({ stored, storedBytes, failed: failed.length, rejected });
        onReady(stored > 0);
    };

    /** The server drops it by itself later on, if it cannot now. */
    const discard = (id: string): void => { api.uploads.discard(id).catch((): void => undefined); };

    async function send(files: File[]): Promise<void> {
        const mine = new AbortController();
        const { signal } = mine;
        const joined = uploadId;
        controller = mine;
        panel.showStarted();
        onReady(false);
        try {
            const outcome = await uploadFiles(files, {
                uploadId: joined, signal, onProgress: (done) => { if (!signal.aborted) panel.showProgress(done); },
            });
            if (signal.aborted) {
                // Emptied meanwhile: a new upload that went up all the same is for nothing.
                if (!joined) discard(outcome.uploadId);
                return;
            }
            controller = null;
            uploadId = outcome.uploadId;
            stored += outcome.stored;
            storedBytes += files
                .filter((file) => !outcome.failed.includes(file))
                .reduce((sum, file) => sum + file.size, 0);
            rejected.push(...outcome.rejected);
            failed.push(...outcome.failed);
            settle();
        } catch (error) {
            if (signal.aborted) return;
            controller = null;
            failed.push(...files);
            settle();
            panel.note(`Upload failed: ${errorText(error)}`);
        }
    }

    /** Keep what this import can use; explain the rest. Hidden files are skipped silently. */
    function accept(files: File[]): void {
        if (controller || taken) return;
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
            settle();
        }
    }

    function reset(): void {
        controller?.abort();
        controller = null;
        if (uploadId) discard(uploadId);
        uploadId = null;
        taken = false;
        stored = 0;
        storedBytes = 0;
        rejected = [];
        failed = [];
        names.clear();
        panel.clear();
        onReady(false);
    }

    bindFileDrop(zone, {
        files: filesInput,
        folder: { input: folderInput, opener: requireQuery('[data-pick-folder]', root) },
        onFiles: accept,
    });
    panel.retry.addEventListener('click', () => {
        const again = failed;
        failed = [];
        void send(again);
    });
    panel.cancel.addEventListener('click', reset);

    const importer: Importer = {
        get uploadId() { return uploadId; },
        setMedia(next: ImportMedia) {
            media = next;
            requireQuery('[data-media]', root).textContent = next;
            requireQuery('[data-formats]', root).textContent = FORMATS[next].label;
            filesInput.accept = FORMATS[next].accept.join(',');
        },
        take() {
            const id = uploadId;
            uploadId = null;
            taken = id !== null;
            panel.setTaken(taken);
            return id;
        },
        giveBack(id) {
            uploadId = id;
            taken = false;
            panel.setTaken(false);
            settle();
        },
        showResult(added, serverRejected, advice) {
            rejected.push(...serverRejected);
            panel.showResult(added, rejected, advice);
        },
        reset,
    };
    importer.setMedia('images');
    return importer;
}
