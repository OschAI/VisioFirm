import { api, receiveFile, saveFile } from './api.js';
import { h, initPopover, readConfig, requireId } from './dom.js';
import { clearSelection, imageCounts, reloadImages, selectedFilenames, bulkSelection } from './imageBrowser.js';
import { vfConfirm } from './ui/dialog.js';
import { initSelects } from './ui/select.js';
import { enhanceStepper } from './ui/stepper.js';
import { followJob, notifyError } from './ui/tray.js';
const ACTIONS = [
    ['assign', 'Assign to people', 'fa-user-plus'],
    ['status', 'Set status', 'fa-list-check'],
    ['accept_predictions', 'Accept predictions', 'fa-check-double'],
    ['discard_predictions', 'Discard predictions', 'fa-trash-can'],
    ['split', 'Set split', 'fa-layer-group'],
    ['tag', 'Tag', 'fa-tags'],
    ['flag', 'Flag for review', 'fa-flag'],
    ['export', 'Export', 'fa-file-export'],
    ['delete', 'Delete images', 'fa-trash'],
];
const STAGES = [
    ['new', 'New'], ['in_progress', 'In progress'], ['submitted', 'Submitted'],
    ['in_review', 'In review'], ['rework', 'Rework'], ['done', 'Done'],
];
const EXPORT_FORMATS = [
    'COCO', 'YOLO', 'PASCAL_VOC', 'CSV', 'MASK', 'KITTI_3D', 'NUSCENES',
    'COCO_VIDEO', 'MOT', 'VISIOFIRM_JSONL', 'VISIOFIRM_PARQUET',
];
function selectEl(options, value, label, onChange) {
    const select = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': label });
    for (const [optionValue, optionLabel] of options) {
        select.append(new Option(optionLabel, optionValue, false, optionValue === value));
    }
    select.addEventListener('change', () => onChange(select.value));
    return select;
}
function textEl(value, placeholder, label, onInput) {
    const input = h('input', { type: 'text', class: 'vf-input', placeholder, 'aria-label': label });
    input.value = value;
    input.addEventListener('input', () => onInput(input.value));
    return input;
}
function resultOf(status) {
    return status.result && typeof status.result === 'object' ? status.result : {};
}
function downloadExport(url, filename) {
    void api.images.downloadExport(url)
        .then((response) => receiveFile(response, filename))
        .then(saveFile)
        .catch((error) => notifyError('Could not download the export', error));
}
export function initBulkActions(project) {
    const config = readConfig();
    const root = requireId('bulk-popover');
    const button = requireId('bulk-btn');
    const panel = requireId('bulk-panel');
    const close = initPopover(root);
    let schema = null;
    let scope = 'matching';
    let action = 'assign';
    let assignTo = new Set();
    let assignKind = 'annotate';
    let assignSplit = false;
    let stage = 'submitted';
    let minConfidence = 0.5;
    let splitName = 'train';
    let tagField = '';
    let tagValue = '';
    let tagMode = 'set';
    let flagReason = 'Flagged in bulk';
    let exportFormat = 'COCO';
    let errorText = '';
    void api.schema.get(project).then((found) => {
        schema = found;
        const preferred = tagFields(found)[0]?.key ?? '';
        if (!tagField)
            tagField = preferred;
    }).catch(() => {
        // Tagging still works once the schema arrives; other actions need none.
    });
    button.addEventListener('click', () => {
        if (panel.hidden)
            return;
        scope = selectedFilenames().length > 0 ? 'selected' : 'matching';
        errorText = '';
        render();
    });
    function tagFields(doc) {
        const fields = doc?.fields ?? [];
        const tagged = fields.filter((field) => (field.group ?? '').toLowerCase() === 'tags'
            && ['choice', 'select', 'multi'].includes(field.type));
        return tagged.length ? tagged : fields.filter((field) => field.key === 'tags');
    }
    function actionIcon() {
        return ACTIONS.find(([value]) => value === action)?.[2] ?? 'fa-list-check';
    }
    function actionLabel() {
        return ACTIONS.find(([value]) => value === action)?.[1] ?? action;
    }
    function render() {
        const selected = selectedFilenames().length;
        const matching = imageCounts()?.matching ?? 0;
        const scopeSeg = h('div', { class: 'vb-segmented vb-bulk__scope', role: 'group', 'aria-label': 'Applies to' }, h('button', {
            type: 'button', class: scope === 'selected' ? 'is-active' : '', 'aria-pressed': String(scope === 'selected'),
            disabled: selected === 0,
            onclick: () => { scope = 'selected'; render(); },
        }, `Selected (${selected.toLocaleString()})`), h('button', {
            type: 'button', class: scope === 'matching' ? 'is-active' : '', 'aria-pressed': String(scope === 'matching'),
            onclick: () => { scope = 'matching'; render(); },
        }, `All matching (${matching.toLocaleString()})`));
        const actionSelect = selectEl(ACTIONS.map(([value, label]) => [value, label]), action, 'Bulk action', (value) => { action = value; errorText = ''; render(); });
        const params = h('div', { class: 'vb-bulk__params' });
        if (action === 'assign') {
            const people = h('div', { class: 'vb-bulk__people', role: 'group', 'aria-label': 'People' });
            for (const username of config.team ?? []) {
                const chip = h('button', {
                    type: 'button', class: 'vf-chip', 'aria-pressed': String(assignTo.has(username)),
                    onclick: () => {
                        if (assignTo.has(username))
                            assignTo.delete(username);
                        else
                            assignTo.add(username);
                        render();
                    },
                }, username);
                if (assignTo.has(username))
                    chip.classList.add('is-active');
                people.append(chip);
            }
            const kinds = h('div', { class: 'vb-segmented', role: 'group', 'aria-label': 'Task' }, ...['annotate', 'review'].map((kind) => h('button', {
                type: 'button', class: assignKind === kind ? 'is-active' : '',
                onclick: () => { assignKind = kind; render(); },
            }, kind === 'annotate' ? 'Annotate' : 'Review')));
            params.append(h('span', { class: 'vb-bulk__label' }, 'Give the images to'), (config.team ?? []).length ? people : h('p', { class: 'vf-hint' }, 'No team members listed; leave empty to return them to the pool.'), h('span', { class: 'vb-bulk__label' }, 'Task'), kinds, h('label', { class: 'vb-bulk__check' }, h('span', {}, 'Share them out between the people'), h('span', { class: 'vf-switch vf-switch--sm' }, h('input', {
                type: 'checkbox', checked: assignSplit, 'aria-label': 'Share them out between the people',
                onchange: (event) => { assignSplit = event.target.checked; },
            }), h('span', {}))));
        }
        else if (action === 'status') {
            params.append(h('span', { class: 'vb-bulk__label' }, 'Set the workflow stage to'), selectEl(STAGES, stage, 'Status', (value) => { stage = value; }));
        }
        else if (action === 'accept_predictions') {
            const input = h('input', {
                type: 'text', class: 'vf-input', 'data-stepper': 'sm', inputmode: 'decimal',
                'aria-label': 'Minimum confidence',
            });
            input.value = String(minConfidence);
            input.addEventListener('input', () => {
                const number = Number(input.value);
                if (input.value.trim() !== '' && Number.isFinite(number))
                    minConfidence = Math.min(1, Math.max(0, number));
            });
            params.append(h('span', { class: 'vb-bulk__label' }, 'Minimum confidence'), input, h('p', { class: 'vf-hint' }, 'Predictions at or above this confidence become annotations.'));
        }
        else if (action === 'discard_predictions') {
            params.append(h('p', { class: 'vf-hint' }, 'Delete the predictions on the matching images. Human annotations stay.'));
        }
        else if (action === 'split') {
            params.append(h('span', { class: 'vb-bulk__label' }, 'Split name'), textEl(splitName, 'train, val, test…', 'Split name', (value) => { splitName = value; }), h('p', { class: 'vf-hint' }, 'Exports draw the split from these assignments; an empty name clears it.'));
        }
        else if (action === 'tag') {
            const fields = tagFields(schema);
            const fieldControl = fields.length
                ? selectEl(fields.map((field) => [field.key, field.key]), tagField || fields[0].key, 'Tag field', (value) => { tagField = value; })
                : textEl(tagField, 'tags', 'Tag field', (value) => { tagField = value; });
            if (fields.length && (!tagField || !fields.some((field) => field.key === tagField)))
                tagField = fields[0].key;
            params.append(h('span', { class: 'vb-bulk__label' }, 'Field'), fieldControl, h('span', { class: 'vb-bulk__label' }, 'Tag value'), textEl(tagValue, 'e.g. night', 'Tag value', (value) => { tagValue = value; }), h('span', { class: 'vb-bulk__label' }, 'Change'), selectEl([['set', 'Set'], ['add', 'Add'], ['remove', 'Remove']], tagMode, 'Tag change', (value) => {
                tagMode = value;
            }));
        }
        else if (action === 'flag') {
            params.append(h('span', { class: 'vb-bulk__label' }, 'Reason'), textEl(flagReason, 'Why these need a look', 'Flag reason', (value) => { flagReason = value; }));
        }
        else if (action === 'export') {
            params.append(h('span', { class: 'vb-bulk__label' }, 'Format'), selectEl(EXPORT_FORMATS.map((name) => [name, name]), exportFormat, 'Export format', (value) => {
                exportFormat = value;
            }), h('p', { class: 'vf-hint' }, 'Builds the archive as a background job; download it from the tray.'));
        }
        else if (action === 'delete') {
            params.append(h('p', { class: 'vf-hint' }, 'Their annotations and predictions go too. This cannot be undone.'));
        }
        const children = [
            h('h3', { class: 'vb-bulk__title' }, 'Bulk actions'),
            scopeSeg,
            actionSelect,
            params,
        ];
        if (errorText)
            children.push(h('p', { class: 'vb-fb__error', role: 'alert' }, errorText));
        children.push(h('div', { class: 'vb-fb__actions' }, h('button', { type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', onclick: () => close() }, 'Cancel'), h('button', {
            type: 'button',
            class: `vf-btn vf-btn--sm vf-btn--primary${action === 'delete' ? ' vf-btn--danger' : ''}`,
            onclick: () => void run(),
        }, h('i', { class: `fas ${actionIcon()}`, 'aria-hidden': 'true' }), 'Run')));
        panel.replaceChildren(...children);
        initSelects(panel);
        panel.querySelectorAll('input[data-stepper]').forEach(enhanceStepper);
    }
    function buildBody() {
        const body = { action };
        if (scope === 'selected') {
            const names = selectedFilenames();
            if (!names.length) {
                errorText = 'Select some images first, or choose All matching.';
                return null;
            }
            body.images = names;
        }
        else {
            const selection = bulkSelection();
            if (selection.filter)
                body.filter = selection.filter;
            if (selection.queue)
                body.queue = selection.queue;
        }
        if (action === 'assign') {
            body.to = [...assignTo];
            body.kind = assignKind;
            body.split_evenly = assignSplit;
        }
        else if (action === 'status') {
            body.stage = stage;
        }
        else if (action === 'accept_predictions') {
            body.min_confidence = minConfidence;
        }
        else if (action === 'split') {
            body.split = splitName.trim();
        }
        else if (action === 'tag') {
            if (!tagField.trim()) {
                errorText = 'Choose the item field to tag.';
                return null;
            }
            if (tagMode !== 'remove' && !tagValue.trim()) {
                errorText = 'Type the tag value.';
                return null;
            }
            body.field = tagField.trim();
            body.value = tagMode === 'remove' && !tagValue.trim() ? null : tagValue.trim();
            body.mode = tagMode;
        }
        else if (action === 'flag') {
            body.reason = flagReason.trim() || 'Flagged in bulk';
        }
        else if (action === 'export') {
            body.format = exportFormat;
        }
        return body;
    }
    async function run() {
        errorText = '';
        const body = buildBody();
        if (!body) {
            render();
            return;
        }
        const selected = scope === 'selected';
        const count = selected ? (body.images?.length ?? 0) : (imageCounts()?.matching ?? 0);
        if (action === 'delete') {
            const confirmed = await vfConfirm({
                title: `Delete ${count.toLocaleString()} image${count === 1 ? '' : 's'}?`,
                body: 'Their annotations and predictions go too. A version tag keeps a copy if you made one.',
                items: selected ? (body.images ?? []).slice(0, 8) : undefined,
                confirm: `Delete ${count.toLocaleString()} image${count === 1 ? '' : 's'}`,
                danger: true,
            });
            if (!confirmed)
                return;
        }
        close();
        const view = {
            noun: actionLabel(),
            icon: actionIcon(),
            title: (status) => {
                const counts = status.counts;
                return counts
                    ? `${actionLabel()} · ${counts.done} / ${counts.total} images`
                    : `${actionLabel()} · ${count.toLocaleString()} images`;
            },
            done: (status) => {
                const result = resultOf(status);
                let title = `${actionLabel()} done`;
                let bodyText = `${count.toLocaleString()} image${count === 1 ? '' : 's'}`;
                if (action === 'delete') {
                    const deleted = Number(result.deleted ?? count);
                    title = `Deleted ${deleted.toLocaleString()} image${deleted === 1 ? '' : 's'}`;
                    bodyText = '';
                    clearSelection();
                }
                else if (action === 'assign') {
                    title = `${Number(result.images ?? count).toLocaleString()} images assigned`;
                    bodyText = `${Number(result.tasks ?? 0).toLocaleString()} tasks`;
                }
                else if (action === 'status') {
                    title = `${Number(result.updated ?? count).toLocaleString()} images set to ${String(result.stage ?? stage)}`;
                    bodyText = '';
                }
                else if (action === 'accept_predictions') {
                    title = `Accepted ${Number(result.accepted ?? 0).toLocaleString()} predictions`;
                    bodyText = '';
                }
                else if (action === 'discard_predictions') {
                    title = `Discarded ${Number(result.deleted ?? 0).toLocaleString()} predictions`;
                    bodyText = '';
                }
                else if (action === 'split') {
                    const name = result.split ? String(result.split) : 'no split';
                    title = `${Number(result.updated ?? count).toLocaleString()} images set to ${name}`;
                    bodyText = '';
                }
                else if (action === 'tag') {
                    title = `${Number(result.updated ?? count).toLocaleString()} images tagged`;
                    bodyText = `${String(result.field ?? tagField)} = ${tagValue || 'removed'}`;
                }
                else if (action === 'flag') {
                    title = `Flagged ${Number(result.flagged ?? count).toLocaleString()} images`;
                    bodyText = flagReason.trim();
                }
                else if (action === 'export') {
                    title = `Exported ${exportFormat} · ${Number(result.images ?? count).toLocaleString()} images`;
                    bodyText = String(result.filename ?? '');
                }
                const actions = action === 'export' && result.url
                    ? [{
                            label: 'Download', icon: 'fa-download', primary: true, keep: true,
                            run: () => downloadExport(String(result.url), String(result.filename ?? 'export.zip')),
                        }]
                    : [];
                void reloadImages();
                return { title, body: bodyText, actions };
            },
            retry: () => { void run(); },
        };
        try {
            const job = await api.images.bulk(project, body);
            void followJob(job, view);
        }
        catch (error) {
            notifyError('Could not start the bulk action', error);
        }
    }
}
//# sourceMappingURL=bulkActions.js.map