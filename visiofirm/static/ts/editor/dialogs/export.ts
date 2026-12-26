/** The Export dialog: a format, then the split; the export itself runs in the tray. */
import { api } from '../../core/api.js';
import { plural, query, queryAll, requireId, setPicked } from '../../core/dom.js';
import { selectedImageUrls } from '../../project/browser/selection.js';
import { downloadInTray } from '../../ui/downloads.js';
import { initModal } from '../../ui/modal.js';
import { projectName } from '../state/page.js';
import { initScope } from './exportScope.js';
import { initSplit, type Split } from './exportSplit.js';

type Step = 'format-tab' | 'split-tab';

/** Show a step, with the footer that goes with it: Next on the formats, Back and Export on the split. */
function showStep(step: Step): void {
    for (const link of queryAll('.tab-link')) {
        const on = link.dataset.tab === step;
        link.classList.toggle('active', on);
        link.setAttribute('aria-selected', String(on));
    }
    for (const content of queryAll('.tab-content')) content.classList.toggle('active', content.id === step);
    requireId('next-export-button').hidden = step === 'split-tab';
    requireId('back-export-button').hidden = step === 'format-tab';
    requireId('confirm-export').hidden = step === 'format-tab';
}

export function initExportDialog(): void {
    const dialog = requireId('export-modal');
    const modal = initModal(dialog);
    const next = requireId<HTMLButtonElement>('next-export-button');
    const confirm = requireId<HTMLButtonElement>('confirm-export');
    const cards = queryAll('.format-card');
    let format: string | null = null;
    let sharesAddUp = true;
    const allow = (): void => { confirm.disabled = !sharesAddUp || scope.contents()?.images === 0; };
    const scope = initScope(allow);
    const split = initSplit((complete) => {
        sharesAddUp = complete;
        allow();
    });

    const pick = (picked: HTMLElement | null): void => {
        format = picked?.dataset.format ?? null;
        next.disabled = format === null;
        scope.count(format);
        requireId('export-pick').hidden = format !== null;
        for (const card of cards) setPicked(card, card === picked, 'selected');
    };
    for (const card of cards) card.addEventListener('click', () => pick(card));
    requireId('export-btn').addEventListener('click', () => {
        modal.open();
        // The format clips load only now, not with every page that has the dialog.
        for (const clip of queryAll<HTMLVideoElement>('video', dialog)) void clip.play().catch(() => {});
        scope.reset();
        pick(null);
        showStep('format-tab');
        split.reset();
    });
    for (const link of queryAll('.tab-link')) {
        link.addEventListener('click', () => showStep(link.dataset.tab === 'split-tab' ? 'split-tab' : 'format-tab'));
    }
    // The button pressed goes away: the focus goes on into the step.
    next.addEventListener('click', () => {
        showStep('split-tab');
        query<HTMLElement>('#split-tab :is(input, button, select):not(:disabled)')?.focus();
    });
    requireId('back-export-button').addEventListener('click', () => {
        showStep('format-tab');
        next.focus();
    });
    confirm.addEventListener('click', () => {
        // The second step can be opened without a format picked: back to where one is.
        if (!format) {
            showStep('format-tab');
            return;
        }
        // The selection, or every image when nothing is selected.
        exportImages(format, query('.format-card.selected strong')?.textContent ?? format, {
            images: selectedImageUrls(), unannotated: scope.unannotated(), counted: scope.contents()?.images, ...split.chosen(),
        });
        modal.close();
    });
}

interface Chosen extends Split {
    images: string[];
    unannotated: boolean;
    /** How many images the server says that it will hold, if it has said so. */
    counted?: number;
}

/** The export runs in the tray: the page stays usable while it builds. */
function exportImages(format: string, name: string, { images, unannotated, counted, choices, ratios }: Chosen): void {
    const of = (count?: number): string => (count === undefined ? '' : ` · ${plural(count, 'image')}`);
    void downloadInTray({
        title: `Exporting ${name}${of(counted)}`,
        done: (contents) => `Exported ${name}${of(contents?.images)}`,
        noun: 'Export',
        fallbackName: `${projectName}_${format}.zip`,
        request: (signal) => api.projects.exportDataset(projectName, {
            format, images: images.length ? images : undefined, unannotated, split_choices: choices, split_ratios: ratios,
        }, signal),
    });
}
