/**
 * Exports and archives, built while the page stays usable: a card in the
 * activity tray follows the request, can cancel it, and saves the file when
 * it is ready, with a button to save it again.
 */
import { receiveFile, saveFile, type MissingFiles, type ReceivedFile } from '../core/files.js';
import { formatBytes, plural } from '../core/dom.js';
import type { ExportContents } from '../core/types.js';
import { runTask } from './tray.js';

export interface DownloadJob {
    /** While it runs: "Exporting COCO · 48 images". */
    title: string;
    /** When it is ready: "Exported COCO · 48 images"; from what the server says that it holds. */
    done: string | ((contents: ExportContents | null) => string);
    /** What it is called if it fails or is cancelled: "Export". */
    noun: string;
    fallbackName: string;
    request: (signal: AbortSignal) => Promise<Response>;
}

/** What the card adds about files an archive lacks: a training run should not start unaware. */
export function missingNote(missing: MissingFiles | null | undefined): { tone: 'ok' | 'warn'; text: string } {
    if (!missing?.count) return { tone: 'ok', text: '' };
    const names = missing.names.slice(0, 3).join(', ') + (missing.count > 3 ? ', …' : '');
    return {
        tone: 'warn',
        text: ` · ${plural(missing.count, 'file')} not on the server or in its storage, and left out: ${names} `
            + '(all in missing_files.txt in the archive)',
    };
}

/** What the card adds about images that nobody annotated. */
function leftOutNote(contents: ExportContents | null): string {
    return contents?.left_out ? ` · ${plural(contents.left_out, 'image')} not annotated, left out` : '';
}

export function downloadInTray(job: DownloadJob): Promise<ReceivedFile | null> {
    return runTask(job.title, async (signal) => {
        const file = await receiveFile(await job.request(signal), job.fallbackName);
        saveFile(file);
        return file;
    }, {
        noun: job.noun,
        icon: 'fa-file-export',
        done: (file) => {
            const { tone, text } = missingNote(file.missing);
            return {
                tone,
                title: typeof job.done === 'string' ? job.done : job.done(file.contents),
                body: `${file.name} · ${formatBytes(file.blob.size)}${leftOutNote(file.contents)}${text}`,
                actions: [{ label: 'Download', icon: 'fa-download', primary: true, keep: true, run: () => saveFile(file) }],
            };
        },
        retry: () => void downloadInTray(job),
    });
}
