/** Where a grid column takes its values from: the part of its dialog that follows the source picked. */
import { h } from '../../core/dom.js';
import type { AggregateOp, ColumnSource, PredictionStat, ProjectSchemaDocument } from '../../core/types.js';
import { attributeLabel } from '../../ui/fields/index.js';
import { AGGREGATE_OPS, PREDICTION_STATS } from '../../ui/fields/schema.js';
import { dress, labelled, selectField, textField, type Entry } from './formDialog.js';
import { schema } from './state.js';

type SourceType = ColumnSource['type'];

/** What has been picked so far; switching the source keeps what the next one also has. */
interface Picks {
    task?: string;
    cls?: string;
    field?: string;
    meta?: string;
    op: AggregateOp;
    /** The attribute an aggregate reads. */
    attribute?: string;
    stat: PredictionStat;
    run?: string;
    agreement: 'task' | 'field';
}

/** The aggregates that read an attribute: the others count. */
const READS_ATTRIBUTE: readonly AggregateOp[] = ['mean', 'sum', 'min', 'max', 'ratio'];

function picksOf(source: ColumnSource | undefined): Picks {
    const picks: Picks = { op: 'count', stat: 'max_confidence', agreement: 'task' };
    switch (source?.type) {
        case 'field': return { ...picks, field: source.field };
        case 'meta': return { ...picks, meta: source.meta };
        case 'count': return { ...picks, task: source.task, cls: source.cls ?? '' };
        case 'agreement': return {
            ...picks, agreement: source.task ? 'task' : 'field', task: source.task ?? undefined, field: source.field ?? undefined,
        };
        case 'aggregate': return { ...picks, task: source.task, cls: source.cls ?? '', op: source.op, attribute: source.field ?? '' };
        case 'prediction': return { ...picks, task: source.task, stat: source.stat, run: source.run_id ?? undefined };
        case undefined: return picks;
    }
}

export interface SourceFields {
    element: HTMLElement;
    /** Show the fields of another source; the task and class picked are asked again. */
    show(type: SourceType): void;
    /** The source picked; throws what is missing. */
    read(): ColumnSource;
}

export function sourceFields(doc: ProjectSchemaDocument, source: ColumnSource | undefined, first: SourceType): SourceFields {
    const element = h('div', { class: 'vf-sdialog__source' });
    const picks = picksOf(source);
    let shown = first;
    const tasks: Entry[] = doc.tasks.map((task) => [task.key, task.name ?? task.key]);
    const fields: Entry[] = doc.fields.map(({ key }) => [key, `${attributeLabel(key)} (${key})`]);

    /** A select that says what is picked in it. */
    const picker = (label: string, entries: readonly Entry[], value: string | undefined, pick: (value: string) => void): HTMLSelectElement => {
        const select = selectField(label, entries, value ?? '');
        select.addEventListener('change', () => pick(select.value));
        return select;
    };
    const taskPicker = (pick = (task: string): void => { picks.task = task; }): HTMLElement =>
        labelled('Task', picker('Task', tasks, picks.task, pick));
    const fieldPicker = (): HTMLElement =>
        labelled('Item field', picker('Item field', fields, picks.field, (field) => { picks.field = field; }));
    const classesOf = (task: string | undefined) => doc.tasks.find(({ key }) => key === task)?.classes ?? [];
    /** The classes of the task picked. */
    const classPicker = (pick: (cls: string) => void, hint?: string): HTMLElement => labelled('Class', picker('Class',
        [['', 'Any class'], ...classesOf(picks.task).map(({ name }): Entry => [name, name])], picks.cls, pick), hint);
    /** The attributes of the class picked, or of the task's classes, then every other. */
    const attributePicker = (): HTMLElement => {
        const own = classesOf(picks.task).filter(({ name }) => !picks.cls || name === picks.cls);
        const all = [...own, ...doc.tasks.flatMap(({ classes }) => classes)].flatMap(({ attributes }) => attributes.map(({ key }) => key));
        const row = labelled('Attribute', picker('Attribute', [['', 'Attribute…'], ...[...new Set(all)].map((key): Entry => [key, key])],
            picks.attribute, (key) => { picks.attribute = key; }));
        row.hidden = !READS_ATTRIBUTE.includes(picks.op);
        return row;
    };

    const parts: Record<SourceType, () => HTMLElement[]> = {
        field: () => [fieldPicker()],
        meta: () => {
            const input = textField('Metadata key', picks.meta ?? '', { placeholder: 'camera' });
            input.addEventListener('input', () => { picks.meta = input.value.trim(); });
            return [labelled('Metadata key', input, 'Read from the item\'s sidecar metadata (camera, site, shift…).')];
        },
        count: () => [
            taskPicker((task) => { Object.assign(picks, { task, cls: '' }); follow('Task'); }),
            classPicker((cls) => { picks.cls = cls; }, 'Objects of this class, or every class when Any.'),
        ],
        agreement: () => [
            labelled('Agreement of', picker('Agreement of', [['task', 'A task across annotators'], ['field', 'An item field across annotators']],
                picks.agreement, (of) => { picks.agreement = of === 'field' ? 'field' : 'task'; follow('Agreement of'); })),
            h('div', {}, picks.agreement === 'task' ? taskPicker() : fieldPicker()),
        ],
        aggregate: () => [
            taskPicker((task) => { Object.assign(picks, { task, cls: '', attribute: '' }); follow('Task'); }),
            classPicker((cls) => { Object.assign(picks, { cls, attribute: '' }); follow('Class'); }),
            labelled('Operation', picker('Aggregate', AGGREGATE_OPS, picks.op, (value) => {
                picks.op = AGGREGATE_OPS.find(([op]) => op === value)?.[0] ?? picks.op;
                follow('Aggregate');
            })),
            attributePicker(),
        ],
        prediction: () => {
            const runs: Entry[] = [['', 'All runs'], ...schema.runs.map((run): Entry =>
                [run.id, `${run.model || run.kind} · ${run.task ?? ''} · ${new Date(run.created_at).toLocaleString()}`])];
            if (picks.run && !runs.some(([id]) => id === picks.run)) runs.push([picks.run, `Run ${picks.run.slice(0, 6)}`]);
            return [
                taskPicker(),
                labelled('Statistic', picker('Statistic', PREDICTION_STATS, picks.stat, (value) => {
                    picks.stat = PREDICTION_STATS.find(([stat]) => stat === value)?.[0] ?? picks.stat;
                })),
                labelled('Run', picker('Run', runs, picks.run, (run) => { picks.run = run || undefined; }),
                    `All runs, or one model run (runs are listed on the Runs & evaluation page).${schema.runsNote}`),
            ];
        },
    };

    function render(): void {
        picks.task ||= doc.tasks[0]?.key;
        element.replaceChildren(...parts[shown]());
        dress(element);
    }

    /** Draw what follows from a choice made in `label`, once its list has closed; the focus stays on it. */
    function follow(label: string): void {
        queueMicrotask(() => {
            render();
            element.querySelector<HTMLElement>(`select[aria-label="${label}"]`)?.focus();
        });
    }

    const needed = (value: string | undefined, otherwise: string): string => {
        if (!value) throw new Error(otherwise);
        return value;
    };
    const task = (): string => needed(picks.task, 'Pick the task');
    const field = (): string => needed(picks.field, 'Pick the item field');
    const reads: Record<SourceType, () => ColumnSource> = {
        field: () => ({ type: 'field', field: field() }),
        meta: () => ({ type: 'meta', meta: needed(picks.meta, 'Name the metadata key') }),
        count: () => ({ type: 'count', task: task(), cls: picks.cls || null }),
        agreement: () => (picks.agreement === 'field'
            ? { type: 'agreement', task: null, field: field() } : { type: 'agreement', task: task(), field: null }),
        aggregate: () => ({
            type: 'aggregate', task: task(), cls: picks.cls || null, op: picks.op,
            field: READS_ATTRIBUTE.includes(picks.op) ? needed(picks.attribute, 'Pick the attribute to aggregate') : null,
        }),
        prediction: () => ({ type: 'prediction', task: task(), stat: picks.stat, ...(picks.run && { run_id: picks.run }) }),
    };

    render();
    return {
        element,
        show: (type) => {
            shown = type;
            Object.assign(picks, { task: undefined, cls: undefined });
            render();
        },
        read: () => reads[shown](),
    };
}
