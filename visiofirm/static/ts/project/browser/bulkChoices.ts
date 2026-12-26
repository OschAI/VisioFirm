/** What can be done to many images at once: for each action what it asks, what it sends, and how it went. */
import { h, plural, readConfig, setPicked } from '../../core/dom.js';
import { isRecord } from '../../core/json.js';
import type { AppConfig, AttributeDef, BulkRequest, ProjectSchemaDocument, QueueKind, Stage } from '../../core/types.js';
import { numberInput, selectOf, textInput } from './filterControls.js';
import type { Option } from './filterRules.js';

type Result = Record<string, unknown>;

export interface BulkAction {
    label: string;
    icon: string;
    /** The fields under the choice of the action; `redraw` when others are needed. */
    fields(redraw: () => void): HTMLElement[];
    /** What to send with the action; throws what a person has to fill in first. */
    request(): Omit<BulkRequest, 'action'>;
    /** How it went, for the `count` images it was asked for. */
    done(result: Result, count: number, sent: BulkRequest): { title: string; body?: string };
}

const STAGES: readonly Option<Stage>[] = [
    ['new', 'New'], ['in_progress', 'In progress'], ['submitted', 'Submitted'],
    ['in_review', 'In review'], ['rework', 'Rework'], ['done', 'Done'],
];

/** Done is a reviewer's where images are reviewed. */
const stages = (): readonly Option<Stage>[] =>
    (readConfig<AppConfig>().canFinish ? STAGES : STAGES.filter(([stage]) => stage !== 'done'));

const label = (text: string): HTMLElement => h('span', { class: 'vb-bulk__label' }, text);
const hint = (text: string): HTMLElement => h('p', { class: 'vf-hint' }, text);
const number = (value: unknown, otherwise: number): string => Number(value ?? otherwise).toLocaleString();
const counted = (shown: string, noun: string): string => `${shown} ${noun}${shown === '1' ? '' : 's'}`;
export const imagesOf = (count: number): string => plural(count, 'image');

/** What is chosen here, kept while the page is open. */
const chosen: {
    readonly people: Set<string>; kind: QueueKind; shareOut: boolean; stage: Stage; minConfidence: number; split: string;
    tagField: string; tagValue: string; tagMode: NonNullable<BulkRequest['mode']>; reason: string; format: string;
} = {
    people: new Set(),
    kind: 'annotate',
    shareOut: false,
    stage: 'submitted',
    minConfidence: 0.5,
    split: 'train',
    tagField: '',
    tagValue: '',
    tagMode: 'set',
    reason: 'Flagged in bulk',
    format: 'COCO',
};

/** The item fields that hold tags: in the "Tags" group, else one named so. */
let tagFields: AttributeDef[] = [];
export function setTagFields({ fields }: ProjectSchemaDocument): void {
    const tagged = fields.filter((field) => (field.group ?? '').toLowerCase() === 'tags'
        && ['choice', 'select', 'multi'].includes(field.type));
    tagFields = tagged.length ? tagged : fields.filter((field) => field.key === 'tags');
}

function assignFields(redraw: () => void): HTMLElement[] {
    const team = readConfig<AppConfig>().team ?? [];
    const people = team.map((username) => {
        const chip = h('button', {
            type: 'button', class: 'vf-chip',
            onclick: () => {
                if (!chosen.people.delete(username)) chosen.people.add(username);
                redraw();
            },
        }, username);
        setPicked(chip, chosen.people.has(username));
        return chip;
    });
    const kinds = (['annotate', 'review'] as const).map((kind) => h('button', {
        type: 'button', class: chosen.kind === kind ? 'is-active' : '', 'aria-pressed': String(chosen.kind === kind),
        onclick: () => {
            chosen.kind = kind;
            redraw();
        },
    }, kind === 'annotate' ? 'Annotate' : 'Review'));
    const share = h('input', {
        type: 'checkbox', checked: chosen.shareOut, 'aria-label': 'Share them out between the people',
        onchange: () => { chosen.shareOut = share.checked; },
    });
    return [
        label('Give the images to'),
        people.length ? h('div', { class: 'vb-bulk__people', role: 'group', 'aria-label': 'People' }, ...people)
            : hint('No team members listed; leave empty to return them to the pool.'),
        label('Task'), h('div', { class: 'vb-segmented', role: 'group', 'aria-label': 'Task' }, ...kinds),
        h('label', { class: 'vb-bulk__check' }, h('span', {}, 'Share them out between the people'),
            h('span', { class: 'vf-switch vf-switch--sm' }, share, h('span', {}))),
    ];
}

function tagInputs(): HTMLElement[] {
    const known = tagFields.map(({ key }) => [key, key] as const);
    if (known.length && !known.some(([key]) => key === chosen.tagField)) chosen.tagField = known[0][0];
    const pick = (value: string): void => { chosen.tagField = value; };
    return [
        label('Field'),
        known.length ? selectOf(known, chosen.tagField, 'Tag field', pick) : textInput(chosen.tagField, 'tags', 'Tag field', pick),
        label('Tag value'), textInput(chosen.tagValue, 'e.g. night', 'Tag value', (value) => { chosen.tagValue = value; }),
        label('Change'),
        selectOf([['set', 'Set'], ['add', 'Add'], ['remove', 'Remove']] as const, chosen.tagMode, 'Tag change', (value) => { chosen.tagMode = value; }),
    ];
}

function tagRequest(): Omit<BulkRequest, 'action'> {
    const field = chosen.tagField.trim();
    const value = chosen.tagValue.trim();
    if (!field) throw new Error('Choose the item field to tag.');
    if (chosen.tagMode !== 'remove' && !value) throw new Error('Type the tag value.');
    return { field, value: value || null, mode: chosen.tagMode };
}

export const BULK_ACTIONS: Record<BulkRequest['action'], BulkAction> = {
    assign: {
        label: 'Assign to people', icon: 'fa-user-plus',
        fields: assignFields,
        request: () => ({ to: [...chosen.people], kind: chosen.kind, split_evenly: chosen.shareOut }),
        done: ({ images, tasks }, count) => ({ title: `${number(images, count)} images assigned`, body: `${number(tasks, 0)} tasks` }),
    },
    status: {
        label: 'Set status', icon: 'fa-list-check',
        fields: () => [label('Set the workflow stage to'), selectOf(stages(), chosen.stage, 'Status', (value) => { chosen.stage = value; })],
        request: () => ({ stage: chosen.stage }),
        done: ({ updated, stage }, count, sent) => ({ title: `${number(updated, count)} images set to ${String(stage ?? sent.stage)}` }),
    },
    accept_predictions: {
        label: 'Accept suggestions', icon: 'fa-check-double',
        fields: () => [
            label('Minimum confidence'),
            numberInput(chosen.minConfidence, 'Minimum confidence', (value) => { chosen.minConfidence = Math.min(1, Math.max(0, value)); }),
            hint('Suggestions at or above this confidence become annotations.'),
        ],
        request: () => ({ min_confidence: chosen.minConfidence }),
        done: ({ accepted }) => ({ title: `Accepted ${counted(number(accepted, 0), 'suggestion')}` }),
    },
    discard_predictions: {
        label: 'Reject suggestions', icon: 'fa-trash-can',
        fields: () => [hint('Delete the suggestions on the matching images. Human annotations stay.')],
        request: () => ({}),
        done: ({ deleted }) => ({ title: `Rejected ${counted(number(deleted, 0), 'suggestion')}` }),
    },
    split: {
        label: 'Set split', icon: 'fa-layer-group',
        fields: () => [
            label('Split name'),
            textInput(chosen.split, 'train, val, test…', 'Split name', (value) => { chosen.split = value; }),
            hint('Exports draw the split from these assignments; an empty name clears it.'),
        ],
        request: () => ({ split: chosen.split.trim() }),
        done: ({ updated, split }, count) => ({ title: `${number(updated, count)} images set to ${split ? String(split) : 'no split'}` }),
    },
    tag: {
        label: 'Tag', icon: 'fa-tags',
        fields: tagInputs,
        request: tagRequest,
        done: ({ updated, field }, count, sent) => ({
            title: `${number(updated, count)} images tagged`,
            body: `${String(field ?? sent.field)} = ${sent.value ? String(sent.value) : 'removed'}`,
        }),
    },
    flag: {
        label: 'Flag for review', icon: 'fa-flag',
        fields: () => [
            label('Reason'),
            textInput(chosen.reason, 'Why these need a look', 'Flag reason', (value) => { chosen.reason = value; }),
        ],
        request: () => ({ reason: chosen.reason.trim() || 'Flagged in bulk' }),
        done: ({ flagged }, count, sent) => ({ title: `Flagged ${number(flagged, count)} images`, body: sent.reason }),
    },
    export: {
        label: 'Export', icon: 'fa-file-export',
        fields: () => {
            const formats = readConfig<AppConfig>().exportFormats ?? [];
            if (!formats.includes(chosen.format)) chosen.format = formats[0] ?? '';
            return [
                label('Format'),
                selectOf(formats.map((name) => [name, name] as const), chosen.format, 'Export format', (value) => { chosen.format = value; }),
                hint('Builds the archive as a background job; download it from the tray.'),
            ];
        },
        request: () => ({ format: chosen.format }),
        done: ({ images, filename }, count, sent) => ({
            title: `Exported ${sent.format} · ${imagesOf(Number(images ?? count))}`, body: String(filename ?? ''),
        }),
    },
    delete: {
        label: 'Delete images', icon: 'fa-trash',
        fields: () => [hint('Their annotations and suggestions go too. This cannot be undone.')],
        request: () => ({}),
        done: ({ deleted }, count) => ({ title: `Deleted ${imagesOf(Number(deleted ?? count))}` }),
    },
};

export const resultOf = (value: unknown): Result => (isRecord(value) ? value : {});
