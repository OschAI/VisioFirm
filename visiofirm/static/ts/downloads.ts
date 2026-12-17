/**
 * Exports and archives, built while the page stays usable: a card in the
 * activity tray follows the request, can cancel it, and saves the file when
 * it is ready, with a button to save it again.
 */
import { receiveFile, saveFile, type ReceivedFile } from './api.js';
import { formatBytes } from './dom.js';
import { runTask } from './ui/tray.js';

export interface DownloadJob {
    /** While it runs: "Exporting COCO · 48 images". */
    title: string;
    /** When it is ready: "Exported COCO · 48 images". */
    done: string;
    /** What it is called if it fails or is cancelled: "Export". */
    noun: string;
    fallbackName: string;
    request: (signal: AbortSignal) => Promise<Response>;
}

export function downloadInTray(job: DownloadJob): Promise<ReceivedFile | null> {
    return runTask(job.title, async (signal) => {
        const file = await receiveFile(await job.request(signal), job.fallbackName);
        saveFile(file);
        return file;
    }, {
        noun: job.noun,
        icon: 'fa-file-export',
        done: (file) => ({
            title: job.done,
            body: `${file.name} · ${formatBytes(file.blob.size)}`,
            actions: [{ label: 'Download', icon: 'fa-download', primary: true, keep: true, run: () => saveFile(file) }],
        }),
        retry: () => void downloadInTray(job),
    });
}
