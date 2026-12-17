/**
 * Exports and archives, built while the page stays usable: a card in the
 * activity tray follows the request, can cancel it, and saves the file when
 * it is ready, with a button to save it again.
 */
import { receiveFile, saveFile } from './api.js';
import { formatBytes } from './dom.js';
import { runTask } from './ui/tray.js';
export function downloadInTray(job) {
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
//# sourceMappingURL=downloads.js.map