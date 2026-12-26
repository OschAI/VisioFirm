/**
 * Bulk actions on the selected images or on every image matching the current
 * filter. Every action runs as a server job and follows in the activity tray,
 * outliving the popover (and the page).
 */
import { api } from '../../core/api.js';
import { errorText, h, initPopover, queryAll, requireId } from '../../core/dom.js';
import { receiveFile, saveFile, type MissingFiles } from '../../core/files.js';
import { isRecord, strings } from '../../core/json.js';
import type { AppConfig, BulkRequest, JobStatus } from '../../core/types.js';
import { whileBusy } from '../../ui/busy.js';
import { vfConfirm } from '../../ui/dialog.js';
import { missingNote } from '../../ui/downloads.js';
import { initSelects } from '../../ui/select.js';
import { enhanceStepper } from '../../ui/stepper.js';
import { followJob, notifyError, type JobView, type Outcome } from '../../ui/tray.js';
import { BULK_ACTIONS, imagesOf, resultOf, setTagFields } from './bulkChoices.js';
import { PROJECT } from './columns.js';
import { selectOf } from './filterControls.js';
import { bulkSelection } from './filters.js';
import { clearSelection, selectedFilenames } from './selection.js';
import { imageCounts, reloadImages } from './source.js';

type Scope = 'selected' | 'matching';
type Action = BulkRequest['action'];
const ACTIONS: readonly Action[] = [
    'assign', 'status', 'accept_predictions', 'discard_predictions', 'split', 'tag', 'flag', 'export', 'delete',
];

function downloadExport(url: string, filename: string): void {
    void api.images.downloadExport(url)
        .then((response) => receiveFile(response, filename))
        .then(saveFile)
        .catch((error: unknown) => notifyError('Could not download the export', error));
}

const missingOf = (value: unknown): MissingFiles | null =>
    (isRecord(value) ? { count: Number(value.count), names: strings(value.names) } : null);

const leftOut = (contents: unknown): string =>
    (isRecord(contents) && contents.left_out ? ` · ${imagesOf(Number(contents.left_out))} not annotated, left out` : '');

/** What came of a job, from what was sent with it: another action may be chosen by now. */
function outcome(sent: BulkRequest, count: number, status: JobStatus): Outcome {
    const result = resultOf(status.result);
    const missing = missingNote(missingOf(result.missing));
    const { title, body = '' } = BULK_ACTIONS[sent.action].done(result, count, sent);
    if (sent.action === 'delete') clearSelection();
    void reloadImages();
    const { url } = result;
    return {
        tone: missing.tone, title, body: `${body}${leftOut(result.contents)}${missing.text}`,
        actions: sent.action === 'export' && url ? [{
            label: 'Download', icon: 'fa-download', primary: true, keep: true,
            run: () => downloadExport(String(url), String(result.filename ?? 'export.zip')),
        }] : [],
    };
}

/**
 * How the tray shows a bulk action of this project found running, whoever
 * started it; null for any other job, and for an export, which changes nothing here.
 */
export function foundBulkView({ kind, target }: JobStatus, refresh: () => void): JobView | null {
    const action = ACTIONS.find((one) => target === `bulk:${PROJECT}:${one}`);
    if (kind !== 'bulk' || !action || action === 'export') return null;
    const { label, icon } = BULK_ACTIONS[action];
    return {
        noun: label,
        icon,
        title: () => label,
        done: () => {
            refresh();
            return { title: `${label}: finished` };
        },
    };
}

/** Start a bulk action and follow it in the tray; Retry sends the same once more. */
async function start(sent: BulkRequest, count: number): Promise<void> {
    const { label, icon } = BULK_ACTIONS[sent.action];
    const again = (): void => void start(sent, count);
    try {
        const job = await api.images.bulk(PROJECT, sent);
        void followJob(job, {
            noun: label,
            icon,
            title: ({ counts }) => `${label} · ${counts ? `${counts.done} / ${counts.total}` : count.toLocaleString()} images`,
            done: (status) => outcome(sent, count, status),
            retry: again,
        });
    } catch (error) {
        notifyError('Could not start the bulk action', error, { retry: again });
    }
}

const confirmDelete = (count: number, names: string[] | undefined): Promise<boolean> => vfConfirm({
    title: `Delete ${imagesOf(count)}?`,
    body: 'Their annotations and suggestions go too. A version tag keeps a copy if you made one.',
    items: names?.slice(0, 8),
    confirm: `Delete ${imagesOf(count)}`,
    danger: true,
});

/** Offers what the server lets the reader do to many images: `canDecide` and the others are what they may besides annotating. */
export function initBulkActions({ canDecide, canImport, canExport, canConfigure }: AppConfig): void {
    const allowed: Partial<Record<Action, boolean | undefined>> = {
        assign: canDecide, accept_predictions: canDecide, discard_predictions: canDecide,
        split: canConfigure, export: canExport, delete: canImport,
    };
    const offered = ACTIONS.filter((one) => !(one in allowed) || allowed[one]);
    const panel = requireId('bulk-panel');
    const close = initPopover(requireId('bulk-popover'));
    let scope: Scope = 'matching';
    let [action] = offered;

    void api.schema.get(PROJECT).then((schema) => {
        setTagFields(schema);
        if (!panel.hidden) render();
        // Without it the field to tag is typed.
    }, (): void => undefined);

    async function run(): Promise<void> {
        const names = scope === 'selected' ? selectedFilenames() : undefined;
        const { filter, queue } = bulkSelection();
        let sent: BulkRequest;
        try {
            if (names && !names.length) throw new Error('Select some images first, or choose All matching.');
            sent = { action, ...(names ? { images: names } : { ...(filter && { filter }), ...(queue && { queue }) }), ...BULK_ACTIONS[action].request() };
        } catch (error) {
            render(errorText(error));
            return;
        }
        const count = names?.length ?? imageCounts()?.matching ?? 0;
        if (sent.action === 'delete' && !(await confirmDelete(count, names))) return;
        close();
        await start(sent, count);
    }

    function render(problem = ''): void {
        const scopeButton = (value: Scope, text: string, count: number) => h('button', {
            type: 'button', class: scope === value ? 'is-active' : '', 'aria-pressed': String(scope === value),
            disabled: value === 'selected' && count === 0,
            onclick: () => {
                scope = value;
                render();
            },
        }, `${text} (${count.toLocaleString()})`);
        const { icon, fields } = BULK_ACTIONS[action];
        const go = h('button', {
            type: 'button', class: `vf-btn vf-btn--sm vf-btn--primary${action === 'delete' ? ' vf-btn--danger' : ''}`,
            onclick: () => void whileBusy(go, run),
        }, h('i', { class: `fas ${icon}`, 'aria-hidden': 'true' }), 'Run');
        panel.replaceChildren(
            h('h2', { class: 'vb-bulk__title' }, 'Bulk actions'),
            h('div', { class: 'vb-segmented vb-bulk__scope', role: 'group', 'aria-label': 'Applies to' },
                scopeButton('selected', 'Selected', selectedFilenames().length),
                scopeButton('matching', 'All matching', imageCounts()?.matching ?? 0)),
            selectOf(offered.map((value) => [value, BULK_ACTIONS[value].label] as const), action, 'Bulk action', (value) => {
                action = value;
                render();
            }),
            h('div', { class: 'vb-bulk__params' }, ...fields(render)),
            ...(problem ? [h('p', { class: 'vb-fb__error', role: 'alert' }, problem)] : []),
            h('div', { class: 'vb-fb__actions' },
                h('button', { type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', onclick: close }, 'Cancel'), go));
        initSelects(panel);
        queryAll<HTMLInputElement>('input[data-stepper]', panel).forEach(enhanceStepper);
    }

    requireId('bulk-btn').addEventListener('click', () => {
        if (panel.hidden) return;
        scope = selectedFilenames().length > 0 ? 'selected' : 'matching';
        render();
    });
}
