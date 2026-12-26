/** The Export dialog: which videos, in which format. */
import { api } from '../core/api.js';
import { h, plural, queryAll, requireId, setPicked } from '../core/dom.js';
import { downloadInTray } from '../ui/downloads.js';
import { initModal } from '../ui/modal.js';
import { notify } from '../ui/tray.js';
import { videoItems } from './loading.js';
import { savedFirst } from './savedFirst.js';
import { projectName } from './state/page.js';

const card = requireId('export-modal');
const modal = initModal(card);
const startButton = requireId<HTMLButtonElement>('export-start');
/** The format picked, and what its card calls it. */
let chosen: { format: string; name: string } | null = null;

function open(): void {
    requireId('videos-checkboxes').replaceChildren(...videoItems.map(({ dataset: { filename = '' } }) => (
        h('label', { class: 'vv-check' }, h('input', { type: 'checkbox', class: 'vf-check', value: filename, checked: true }), filename))));
    modal.open();
}

async function start(): Promise<void> {
    const videos = queryAll<HTMLInputElement>('#videos-checkboxes input:checked').map((input) => input.value);
    if (!chosen || !videos.length) {
        notify({ tone: 'warn', title: 'Pick a format and at least one video' });
        return;
    }
    const { format, name } = chosen;
    const extractFrames = requireId<HTMLInputElement>('extract-frames').checked;
    // The export reads the annotations from the server.
    if (!(await savedFirst('Nothing exported'))) return;
    modal.close();
    const what = `${name} · ${plural(videos.length, 'video')}`;
    void downloadInTray({
        title: `Exporting ${what}`,
        done: `Exported ${what}`,
        noun: 'Export',
        fallbackName: `${projectName}_${format}.zip`,
        request: (signal) => api.projects.exportDataset(projectName, { format, videos, extract_frames: extractFrames }, signal),
    });
}

export function initExportDialog(): void {
    const options = queryAll<HTMLButtonElement>('.format-option', card);
    for (const option of options) {
        option.addEventListener('click', () => {
            for (const other of options) setPicked(other, other === option, 'selected');
            const format = option.dataset.value ?? '';
            chosen = { format, name: option.querySelector('span')?.textContent ?? format };
            startButton.disabled = false;
        });
    }
    requireId('export-btn').addEventListener('click', open);
    startButton.addEventListener('click', () => void start());
}
