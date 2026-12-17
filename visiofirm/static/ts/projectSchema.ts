/**
 * The project settings' Tasks & fields editor: the project.json document in a
 * visual builder and a typed JSON tab, with an impact preview for destructive
 * changes, custom grid columns, schema versions, templates, project.json
 * import/export and copy-from-project.
 */
import { api, ApiError } from './api.js';
import { errorText, flash, h, queryAll, requireId } from './dom.js';
import { annotationTypeUI, isTimeline } from './annotypes/registry.js';
import {
    AGGREGATE_OPS, COLUMN_FORMATS, FIELD_TYPE_LABELS, PREDICTION_STATS, SOURCE_LABELS,
    resolveFormat, sourceLabel,
} from './schemaData.js';
import { attributeLabel, hotkeyOf } from './fields/index.js';
import { BUILTIN_KEYS } from './gridColumns.js';
import { ClassKeys } from './classKeys.js';
import { keyLabel } from './keys.js';
import { vfConfirm, vfPrompt } from './ui/dialog.js';
import { recordKey } from './ui/keyRecorder.js';
import { enhanceSelect } from './ui/select.js';
import { enhanceStepper } from './ui/stepper.js';
import { followJob, notify, notifyError } from './ui/tray.js';
import type {
    AggregateColumnSource, AggregateOp, AgreementColumnSource, AttributeDef, ClassSchema, ColumnDoc, ColumnFormat,
    ColumnSource, JsonValue, Media, PredictionColumnSource, PredictionRunOut, PredictionStat,
    ProjectSchemaDocument, SchemaApplyResult, SchemaImpact, SchemaVersionOut, TaskDoc,
} from './types.js';
import { keyCaps } from './ui/keyCaps.js';

export interface ProjectSchemaOptions {
    project: string;
    media: Media;
    writer: boolean;
    /** Called after a save to refresh the tasks / classes cards. */
    onSaved?: () => void;
}

const MAX_COLUMNS = 10;

let options: ProjectSchemaOptions | null = null;
let saved: ProjectSchemaDocument | null = null;
let working: ProjectSchemaDocument | null = null;
/** The document being viewed from history, read-only in the JSON tab. */
let viewingVersion: number | null = null;
let versions: SchemaVersionOut[] = [];
let tab: 'builder' | 'json' = 'builder';
let busy = false;
let jsonText = '';
/** Prediction runs, for the optional run filter of a prediction column. */
let columnRuns: PredictionRunOut[] = [];

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;
const feedback = () => requireId('schema-feedback');

function cleanDoc(doc: ProjectSchemaDocument): ProjectSchemaDocument {
    const out = clone(doc);
    delete out.version;
    for (const defn of [...out.fields, ...out.tasks.flatMap((task) => task.classes.flatMap((cls) => cls.attributes))]) {
        const raw = defn as unknown as Record<string, unknown>;
        for (const key of Object.keys(raw)) {
            if (raw[key] === null || raw[key] === undefined) delete raw[key];
        }
    }
    return out;
}

function isDirty(): boolean {
    if (!working || !saved) return false;
    return JSON.stringify(cleanDoc(working)) !== JSON.stringify(cleanDoc(saved));
}

function updateStatus(text?: string): void {
    const status = document.getElementById('schema-status');
    if (!status) return;
    if (text) {
        status.textContent = text;
        status.classList.remove('is-dirty');
        return;
    }
    if (!saved) {
        status.textContent = '';
        return;
    }
    const dirty = isDirty();
    status.textContent = dirty ? '1 unsaved change' : `Saved · version ${saved.version ?? 1}`;
    status.classList.toggle('is-dirty', dirty);
    const save = document.getElementById('schema-save');
    if (save instanceof HTMLButtonElement) save.disabled = !options?.writer || busy || !dirty || viewingVersion !== null;
    const addField = document.getElementById('field-add');
    if (addField instanceof HTMLButtonElement) addField.disabled = !options?.writer || viewingVersion !== null;
    const addColumn = document.getElementById('column-add');
    if (addColumn instanceof HTMLButtonElement) addColumn.disabled = !options?.writer || viewingVersion !== null
        || (working?.columns.length ?? 0) >= MAX_COLUMNS;
}

function errorFlash(error: unknown): void {
    flash(feedback(), errorText(error), 'error');
}

// ------------------------------------------------------------- field dialogs

function labelled(text: string, control: HTMLElement, hint?: string): HTMLElement {
    return h('div', { class: 'vf-sdialog__row' },
        h('span', { class: 'vf-sdialog__label' }, text),
        h('span', { class: 'vf-sdialog__control' }, control, hint ? h('span', { class: 'vf-hint' }, hint) : null));
}

function fieldSelect(label: string, entries: Array<[string, string]>, value: string): HTMLSelectElement {
    const select = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': label });
    for (const [optionValue, text] of entries) select.append(h('option', { value: optionValue }, text));
    select.value = entries.some(([optionValue]) => optionValue === value) ? value : '';
    return select;
}

function parseDefaultFor(defn: AttributeDef, raw: string): JsonValue | undefined {
    const text = raw.trim();
    if (text === '') return undefined;
    if (defn.type === 'bool' || defn.type === 'boolean') {
        if (text === 'true' || text === '1') return true;
        if (text === 'false' || text === '0') return false;
        throw new Error('Default must be true or false');
    }
    if (['number', 'count', 'rating'].includes(defn.type)) {
        const value = Number(text);
        if (!Number.isFinite(value)) throw new Error('Default must be a number');
        return value;
    }
    if (defn.type === 'multi') return text.split(',').map((item) => item.trim()).filter(Boolean);
    return text;
}

function defaultToText(value: unknown): string {
    if (value === undefined || value === null) return '';
    if (Array.isArray(value)) return value.join(', ');
    if (typeof value === 'boolean') return value ? 'true' : 'false';
    return String(value);
}

function parseConditionValue(defn: AttributeDef | undefined, text: string): JsonValue {
    if (!defn) return text;
    if (defn.type === 'bool' || defn.type === 'boolean') return text === 'true' || text === '1';
    if (['number', 'count', 'rating'].includes(defn.type)) return Number(text);
    return text;
}

interface FieldDialogOptions {
    title: string;
    defn: AttributeDef;
    mode: 'item' | 'attribute';
    video: boolean;
    siblings: readonly AttributeDef[];
    tasks: readonly TaskDoc[];
}

function openFieldDialog(config: FieldDialogOptions): Promise<AttributeDef | null> {
    return new Promise((resolve) => {
        const defn = clone(config.defn);
        const itemMode = config.mode === 'item';
        const typeValues: Array<[string, string]> = [
            ['select', 'Choice'], ['multi', 'Multi-choice'], ['bool', 'Boolean'], ['number', 'Number'],
            ['count', 'Count'], ['rating', 'Rating'], ['text', 'Text'], ['date', 'Date'], ['datetime', 'Date-time'],
        ];
        if (!typeValues.some(([value]) => value === defn.type)) {
            typeValues.push([defn.type, FIELD_TYPE_LABELS[defn.type] ?? defn.type]);
        }
        const key = h('input', { type: 'text', class: 'vf-input', value: defn.key, 'aria-label': 'Field key', autocomplete: 'off', spellcheck: 'false', placeholder: 'time_of_day' });
        const type = fieldSelect('Field type', typeValues, defn.type);
        const optionsInput = h('input', { type: 'text', class: 'vf-input', value: (defn.options ?? []).join(', '), 'aria-label': 'Options', placeholder: 'day, dusk, night', autocomplete: 'off' });
        const required = h('input', { type: 'checkbox', class: 'vf-check', 'aria-label': 'Required' });
        required.checked = Boolean(defn.required);
        const hotkeyChoices: Array<[string, string]> = [['', 'None']];
        if (itemMode) {
            for (let n = 1; n <= 9; n++) hotkeyChoices.push([`shift+${n}`, keyLabel(`shift+${n}`)]);
            for (let n = 1; n <= 9; n++) hotkeyChoices.push([`alt+${n}`, keyLabel(`alt+${n}`)]);
        } else {
            for (let n = 1; n <= 9; n++) hotkeyChoices.push([String(n), keyLabel(`alt+${n}`)]);
        }
        if (defn.hotkey && !hotkeyChoices.some(([value]) => value === defn.hotkey)) {
            hotkeyChoices.push([defn.hotkey, keyLabel(hotkeyOf(defn) ?? '')]);
        }
        const hotkey = fieldSelect('Hotkey', hotkeyChoices, defn.hotkey ?? '');
        const scope = fieldSelect('Scope', [['frame', 'Frame'], ['track', 'Track']], defn.scope ?? 'frame');
        const group = h('input', { type: 'text', class: 'vf-input', value: defn.group ?? '', 'aria-label': 'Group', placeholder: 'Context', autocomplete: 'off' });
        const description = h('input', { type: 'text', class: 'vf-input', value: defn.description ?? '', 'aria-label': 'Description', placeholder: 'Optional help text', autocomplete: 'off' });
        const defaultInput = h('input', { type: 'text', class: 'vf-input', value: defaultToText(defn.default), 'aria-label': 'Default value', placeholder: 'Optional', autocomplete: 'off' });
        const defaultFrom = h('input', { type: 'text', class: 'vf-input', value: defn.default_from ?? '', 'aria-label': 'Default from metadata', placeholder: 'meta.device', autocomplete: 'off' });
        const minInput = h('input', { type: 'text', class: 'vf-input', 'data-stepper': 'sm', inputmode: 'decimal', value: defn.min !== undefined && defn.min !== null ? String(defn.min) : '', 'aria-label': 'Minimum' });
        const maxInput = h('input', { type: 'text', class: 'vf-input', 'data-stepper': 'sm', inputmode: 'decimal', value: defn.max !== undefined && defn.max !== null ? String(defn.max) : '', 'aria-label': 'Maximum' });
        const patternInput = h('input', { type: 'text', class: 'vf-input vf-mono', value: defn.pattern ?? '', 'aria-label': 'Pattern', placeholder: '[A-Z]{2}[0-9]{2}', autocomplete: 'off' });
        const toleranceInput = h('input', { type: 'text', class: 'vf-input', 'data-stepper': 'sm', inputmode: 'decimal', value: defn.tolerance !== undefined && defn.tolerance !== null ? String(defn.tolerance) : '', 'aria-label': 'Tolerance' });
        const showIfField = fieldSelect('Show when field',
            [['', 'Always shown'], ...config.siblings.filter((other) => other.type !== 'multi')
                .map((other) => [other.key, attributeLabel(other.key)] as [string, string])],
            defn.show_if?.field ?? '');
        const showIfValue = h('input', {
            type: 'text', class: 'vf-input',
            value: defn.show_if?.equals !== undefined
                ? String(defn.show_if.equals)
                : Array.isArray(defn.show_if?.in) ? defn.show_if.in.map(String).join(', ') : '',
            'aria-label': 'Show when value', placeholder: 'Value', autocomplete: 'off',
        });
        const eventTasks = config.tasks.filter((task) => task.type === 'event');
        const deriveTask = fieldSelect('Derive from event task',
            [['', 'Not derived'], ...eventTasks.map((task) => [task.key, task.name ?? task.key] as [string, string])],
            defn.derive?.task ?? '');
        const deriveMode = fieldSelect('Derive mode', [['must_match', 'Must match'], ['suggest', 'Suggest only']], defn.derive?.mode ?? 'must_match');
        const optionsRow = labelled('Options (comma separated)', optionsInput, 'For choice and multi-choice fields.');
        const minRow = labelled('Minimum', minInput);
        const maxRow = labelled('Maximum', maxInput);
        const patternRow = labelled('Pattern', patternInput, 'Regular expression a text value must match whole.');
        const toleranceRow = labelled('Agreement tolerance', toleranceInput, 'Numbers and dates in days; ratings ±k.');
        const defaultFromRow = labelled('Default from metadata', defaultFrom, 'e.g. meta.device fills an empty field from the item\'s metadata.');
        const scopeRow = labelled('Scope', scope, 'Video tracks keep one value; frames one per frame.');
        const deriveRow = labelled('Derive count from events', deriveTask);
        const deriveModeRow = labelled('Derive mode', deriveMode);
        const showIfRow = labelled('Show only when', showIfField);
        const showIfValueRow = labelled('Equals', showIfValue);

        const syncVisibility = (): void => {
            const t = type.value;
            optionsRow.hidden = !['select', 'choice', 'multi'].includes(t);
            minRow.hidden = !['number', 'count', 'rating'].includes(t);
            maxRow.hidden = !['number', 'count', 'rating'].includes(t);
            patternRow.hidden = t !== 'text';
            toleranceRow.hidden = !['number', 'count', 'rating', 'text', 'date', 'datetime'].includes(t);
            scopeRow.hidden = !(config.video && !itemMode);
            defaultFromRow.hidden = !itemMode;
            deriveRow.hidden = !(itemMode && t === 'count');
            deriveModeRow.hidden = deriveRow.hidden || !deriveTask.value;
            showIfRow.hidden = !config.siblings.length;
            showIfValueRow.hidden = !config.siblings.length || !showIfField.value;
        };
        type.addEventListener('change', syncVisibility);
        showIfField.addEventListener('change', syncVisibility);
        deriveTask.addEventListener('change', syncVisibility);

        const errorLine = h('p', { class: 'vf-flash vf-flash-error', role: 'alert', hidden: true });
        let result: AttributeDef | null = null;
        const form = h('form', { class: 'vf-sdialog__form' },
            h('div', { class: 'vf-sdialog__grid' },
                labelled('Key', key, 'Unique in this task or project.'),
                labelled('Type', type),
                optionsRow,
                labelled('Required', h('span', { class: 'vf-check-wrap' }, required)),
                labelled('Hotkey', hotkey),
                scopeRow,
                labelled('Group', group, 'Item fields with group "Tags" appear in the editor\'s bottom bar.'),
                labelled('Description', description),
                labelled('Default', defaultInput),
                defaultFromRow,
                minRow, maxRow, patternRow, toleranceRow,
                showIfRow, showIfValueRow, deriveRow, deriveModeRow),
            errorLine);
        const titleId = `vf-fdialog-${Date.now()}`;
        const dialog = h('dialog', { class: 'vf-dialog vf-sdialog', 'aria-labelledby': titleId });
        const save = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary' }, 'Save field');
        const cancel = h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close('') }, 'Cancel');
        form.prepend(h('div', { class: 'vf-dialog__head' }, h('div', {},
            h('h2', { id: titleId }, config.title),
            h('p', {}, itemMode ? 'A typed value asked once for every item.' : 'Shown when an object of this class is selected.'))));
        form.append(h('div', { class: 'vf-modal-actions' }, cancel, save));
        dialog.append(form);
        dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(''); });
        dialog.addEventListener('close', () => {
            dialog.remove();
            resolve(result);
        });

        function buildField(): AttributeDef | null {
            try {
                const fieldKey = key.value.trim();
                if (!/^[a-zA-Z_][a-zA-Z0-9_-]{0,63}$/.test(fieldKey)) {
                    throw new Error('The key starts with a letter or underscore and uses letters, digits, _ or -.');
                }
                if (config.siblings.some((other) => other.key === fieldKey && other !== config.defn)) {
                    throw new Error(`Another field already uses the key "${fieldKey}"`);
                }
                const out: AttributeDef = { key: fieldKey, type: type.value as AttributeDef['type'] };
                if (['select', 'choice', 'multi'].includes(out.type)) {
                    const options = optionsInput.value.split(',').map((item) => item.trim()).filter(Boolean);
                    if (!options.length) throw new Error('A choice or multi-choice field needs at least one option');
                    if (new Set(options).size !== options.length) throw new Error('Options must be unique');
                    out.options = options;
                }
                if (required.checked) out.required = true;
                if (hotkey.value) out.hotkey = hotkey.value;
                if (config.video && !itemMode) out.scope = scope.value as AttributeDef['scope'];
                if (group.value.trim()) out.group = group.value.trim();
                if (description.value.trim()) out.description = description.value.trim();
                const defaultValue = parseDefaultFor(out, defaultInput.value);
                if (defaultValue !== undefined) out.default = defaultValue;
                if (itemMode && defaultFrom.value.trim()) {
                    if (!/^meta\.[a-zA-Z_][a-zA-Z0-9_-]{0,63}$/.test(defaultFrom.value.trim())) {
                        throw new Error('Default from metadata reads meta.<key>');
                    }
                    out.default_from = defaultFrom.value.trim();
                }
                const numberOrUndefined = (input: HTMLInputElement, label: string): number | undefined => {
                    const text = input.value.trim();
                    if (text === '') return undefined;
                    const value = Number(text);
                    if (!Number.isFinite(value)) throw new Error(`${label} must be a number`);
                    return value;
                };
                if (!minRow.hidden) {
                    const min = numberOrUndefined(minInput, 'Minimum');
                    if (min !== undefined) out.min = min;
                }
                if (!maxRow.hidden) {
                    const max = numberOrUndefined(maxInput, 'Maximum');
                    if (max !== undefined) out.max = max;
                }
                if (out.min !== undefined && out.max !== undefined && out.min > out.max) {
                    throw new Error('Minimum must not be greater than maximum');
                }
                if (!patternRow.hidden && patternInput.value.trim()) out.pattern = patternInput.value.trim();
                if (!toleranceRow.hidden) {
                    const tolerance = numberOrUndefined(toleranceInput, 'Tolerance');
                    if (tolerance !== undefined) out.tolerance = tolerance;
                }
                if (!showIfRow.hidden && showIfField.value) {
                    if (showIfField.value === fieldKey) throw new Error('A field cannot depend on itself');
                    const raw = showIfValue.value.trim();
                    if (!raw) throw new Error('Give the value the other field must have');
                    const target = config.siblings.find((other) => other.key === showIfField.value);
                    const listType = target?.type === 'multi' || target?.type === 'select' || target?.type === 'choice';
                    if (listType && raw.includes(',')) {
                        const parts = raw.split(',').map((item) => item.trim()).filter(Boolean);
                        out.show_if = { field: showIfField.value, in: parts.map((part) => parseConditionValue(target, part)) };
                    } else if (target?.type === 'multi') {
                        out.show_if = { field: showIfField.value, in: [parseConditionValue(target, raw)] };
                    } else {
                        out.show_if = { field: showIfField.value, equals: parseConditionValue(target, raw) };
                    }
                }
                if (!deriveRow.hidden && deriveTask.value) {
                    out.derive = { task: deriveTask.value, mode: deriveMode.value as 'must_match' | 'suggest' };
                }
                return out;
            } catch (error) {
                errorLine.textContent = errorText(error);
                errorLine.hidden = false;
                return null;
            }
        }

        form.addEventListener('submit', (event) => {
            event.preventDefault();
            errorLine.hidden = true;
            // Validate before closing so the dialog stays open on an error.
            const built = buildField();
            if (!built) return;
            result = built;
            dialog.close('ok');
        });
        document.body.append(dialog);
        enhanceSelects(dialog);
        syncVisibility();
        dialog.showModal();
        dialog.querySelector<HTMLElement>('input, button')?.focus();
    });
}

function enhanceSelects(root: ParentNode): void {
    queryAll<HTMLSelectElement>('select.vf-select', root).forEach((select) => enhanceSelect(select));
    queryAll<HTMLInputElement>('input[data-stepper]', root).forEach((input) => enhanceStepper(input));
}

// ------------------------------------------------------------ column dialogs

function allFieldKeys(schema: ProjectSchemaDocument): string[] {
    const keys = new Set<string>();
    for (const task of schema.tasks) {
        for (const cls of task.classes) {
            for (const attr of cls.attributes) keys.add(attr.key);
        }
    }
    return [...keys];
}

function taskClasses(task: TaskDoc): string[] {
    return task.classes.map((cls) => cls.name);
}

function openColumnDialog(schema: ProjectSchemaDocument, column: ColumnDoc | null): Promise<ColumnDoc | null> {
    return new Promise((resolve) => {
        const isNew = column === null;
        const key = h('input', { type: 'text', class: 'vf-input', value: column?.key ?? '', 'aria-label': 'Column key', placeholder: 'auto from the name', autocomplete: 'off', spellcheck: 'false' });
        const name = h('input', { type: 'text', class: 'vf-input', value: column?.name ?? '', 'aria-label': 'Column name', required: true, placeholder: 'Pedestrians', autocomplete: 'off' });
        const sourceType = fieldSelect('Column source', Object.entries(SOURCE_LABELS) as Array<[string, string]>,
            column?.source.type ?? 'count');
        const sourceBox = h('div', { class: 'vf-sdialog__source' });
        const format = fieldSelect('Format', [['', 'Derive from the source'], ...COLUMN_FORMATS.map((fmt) => [fmt, fmt] as [string, string])],
            column?.format ?? '');
        const sortable = h('input', { type: 'checkbox', class: 'vf-check', 'aria-label': 'Sortable' });
        sortable.checked = column?.sortable !== false;
        const filterable = h('input', { type: 'checkbox', class: 'vf-check', 'aria-label': 'Filterable' });
        filterable.checked = column?.filterable !== false;
        const inGrid = h('input', { type: 'checkbox', class: 'vf-check', 'aria-label': 'Show in the grid' });
        inGrid.checked = column?.show_in_grid !== false;
        const inEditor = h('input', { type: 'checkbox', class: 'vf-check', 'aria-label': 'Show in the editor' });
        inEditor.checked = column?.show_in_editor === true;

        const taskEntries: Array<[string, string]> = schema.tasks.map((task) => [task.key, task.name ?? task.key]);
        const fieldEntries: Array<[string, string]> = schema.fields.map((defn) => [defn.key, `${attributeLabel(defn.key)} (${defn.key})`]);
        const state: { task?: string; cls?: string; field?: string; meta?: string; op?: AggregateOp; stat?: PredictionStat; runId?: string; agreement?: 'task' | 'field'; attr?: string } = {};
        if (column) {
            const source = column.source;
            if (source.type === 'field') state.field = source.field;
            else if (source.type === 'meta') state.meta = source.meta;
            else if (source.type === 'count') { state.task = source.task; state.cls = source.cls ?? ''; }
            else if (source.type === 'agreement') { state.agreement = source.task ? 'task' : 'field'; state.task = source.task ?? undefined; state.field = source.field ?? undefined; }
            else if (source.type === 'aggregate') {
                state.task = source.task; state.cls = source.cls ?? ''; state.op = source.op; state.attr = source.field ?? '';
            } else if (source.type === 'prediction') {
                state.task = source.task; state.stat = source.stat; state.runId = source.run_id ?? undefined;
            }
        }

        const classSelect = (label: string, taskKey: string | undefined, value: string): HTMLSelectElement => {
            const task = schema.tasks.find((candidate) => candidate.key === taskKey);
            const entries: Array<[string, string]> = [['', 'Any class'], ...(task ? taskClasses(task).map((cls) => [cls, cls] as [string, string]) : [])];
            return fieldSelect(label, entries, value);
        };
        const attributeSelect = (label: string, taskKey: string | undefined, clsValue: string, value: string): HTMLSelectElement => {
            const task = schema.tasks.find((candidate) => candidate.key === taskKey);
            const keys = new Set<string>();
            for (const cls of task?.classes ?? []) {
                if (clsValue && cls.name !== clsValue) continue;
                for (const attr of cls.attributes) keys.add(attr.key);
            }
            for (const candidate of allFieldKeys(schema)) keys.add(candidate);
            const entries: Array<[string, string]> = [['', 'Attribute…'], ...[...keys].map((k) => [k, k] as [string, string])];
            return fieldSelect(label, entries, value);
        };

        function renderSource(): void {
            sourceBox.replaceChildren();
            const type = sourceType.value as ColumnSource['type'];
            if ((type === 'count' || type === 'aggregate' || type === 'prediction' || type === 'agreement')
                && type !== 'agreement' || (type === 'agreement' && (state.agreement ?? 'task') === 'task')) {
                if (!state.task) state.task = taskEntries[0]?.[0];
            }
            if (type === 'field') {
                const select = fieldSelect('Item field', fieldEntries, state.field ?? '');
                select.addEventListener('change', () => { state.field = select.value; });
                sourceBox.append(labelled('Item field', select));
            } else if (type === 'meta') {
                const input = h('input', { type: 'text', class: 'vf-input', value: state.meta ?? '', 'aria-label': 'Metadata key', placeholder: 'camera', autocomplete: 'off' });
                input.addEventListener('input', () => { state.meta = input.value.trim(); });
                sourceBox.append(labelled('Metadata key', input, 'Read from the item\'s sidecar metadata (camera, site, shift…).'));
            } else if (type === 'count') {
                const taskSel = fieldSelect('Task', taskEntries, state.task ?? '');
                let clsSel = classSelect('Class', state.task, state.cls ?? '');
                taskSel.addEventListener('change', () => {
                    state.task = taskSel.value; state.cls = '';
                    const nextCls = classSelect('Class', state.task, '');
                    clsSel.replaceWith(nextCls);
                    clsSel = nextCls;
                    clsSel.addEventListener('change', () => { state.cls = clsSel.value; });
                });
                clsSel.addEventListener('change', () => { state.cls = clsSel.value; });
                sourceBox.append(labelled('Task', taskSel), labelled('Class', clsSel, 'Objects of this class, or every class when Any.'));
            } else if (type === 'agreement') {
                const mode = fieldSelect('Agreement of', [['task', 'A task across annotators'], ['field', 'An item field across annotators']], state.agreement ?? 'task');
                const holder = h('div');
                const renderHolder = (): void => {
                    holder.replaceChildren();
                    if (mode.value === 'task') {
                        if (!state.task) state.task = taskEntries[0]?.[0];
                        const select = fieldSelect('Task', taskEntries, state.task ?? '');
                        select.addEventListener('change', () => { state.task = select.value; });
                        holder.append(labelled('Task', select));
                    } else {
                        const select = fieldSelect('Item field', fieldEntries, state.field ?? '');
                        select.addEventListener('change', () => { state.field = select.value; });
                        holder.append(labelled('Item field', select));
                    }
                };
                mode.addEventListener('change', () => { state.agreement = mode.value as 'task' | 'field'; renderHolder(); });
                renderHolder();
                sourceBox.append(labelled('Agreement of', mode), holder);
            } else if (type === 'aggregate') {
                const taskSel = fieldSelect('Task', taskEntries, state.task ?? '');
                let clsSel = classSelect('Class', state.task, state.cls ?? '');
                let fieldSel = attributeSelect('Attribute', state.task, state.cls ?? '', state.attr ?? '');
                const opSel = fieldSelect('Aggregate', AGGREGATE_OPS as Array<[string, string]>, state.op ?? 'count');
                state.op = opSel.value as AggregateOp;
                const fieldRow = labelled('Attribute', fieldSel);
                const syncFieldHidden = (): void => {
                    fieldRow.hidden = ['count', 'text_ratio', 'text_count'].includes(opSel.value);
                };
                let onCls: () => void;
                taskSel.addEventListener('change', () => {
                    state.task = taskSel.value; state.cls = ''; state.attr = '';
                    const nextCls = classSelect('Class', state.task, '');
                    clsSel.replaceWith(nextCls); clsSel = nextCls;
                    clsSel.addEventListener('change', () => onCls());
                    const nextField = attributeSelect('Attribute', state.task, '', '');
                    fieldSel.replaceWith(nextField); fieldSel = nextField;
                    fieldSel.addEventListener('change', () => { state.attr = fieldSel.value; });
                });
                onCls = (): void => {
                    state.cls = clsSel.value; state.attr = '';
                    const nextField = attributeSelect('Attribute', state.task, state.cls, '');
                    fieldSel.replaceWith(nextField); fieldSel = nextField;
                    fieldSel.addEventListener('change', () => { state.attr = fieldSel.value; });
                };
                clsSel.addEventListener('change', onCls);
                fieldSel.addEventListener('change', () => { state.attr = fieldSel.value; });
                opSel.addEventListener('change', () => { state.op = opSel.value as AggregateOp; syncFieldHidden(); });
                state.op ||= 'count';
                if (opSel.value !== state.op) syncFieldHidden();
                syncFieldHidden();
                sourceBox.append(labelled('Task', taskSel), labelled('Class', clsSel), labelled('Operation', opSel), fieldRow);
            } else if (type === 'prediction') {
                const taskSel = fieldSelect('Task', taskEntries, state.task ?? '');
                const statSel = fieldSelect('Statistic', PREDICTION_STATS as Array<[string, string]>, state.stat ?? 'max_confidence');
                taskSel.addEventListener('change', () => { state.task = taskSel.value; });
                statSel.addEventListener('change', () => { state.stat = statSel.value as PredictionStat; });
                state.stat ||= 'max_confidence';
                const runEntries: Array<[string, string]> = [['', 'All runs'],
                    ...columnRuns.map((run) => [run.id, `${run.model || run.kind} · ${run.task ?? ''} · ${new Date(run.created_at).toLocaleString()}`] as [string, string])];
                if (state.runId && !runEntries.some(([value]) => value === state.runId)) {
                    runEntries.push([state.runId, `Run ${state.runId.slice(0, 6)}`]);
                }
                const runSel = fieldSelect('Run', runEntries, state.runId ?? '');
                runSel.addEventListener('change', () => { state.runId = runSel.value || undefined; });
                sourceBox.append(labelled('Task', taskSel), labelled('Statistic', statSel),
                    labelled('Run', runSel, 'All runs, or one prediction run (runs are listed on the Runs & evaluation page).'));
            }
            enhanceSelects(sourceBox);
        }
        sourceType.addEventListener('change', () => { state.task = undefined; state.cls = undefined; renderSource(); });

        const errorLine = h('p', { class: 'vf-flash vf-flash-error', role: 'alert', hidden: true });
        const titleId = `vf-cdialog-${Date.now()}`;
        const dialog = h('dialog', { class: 'vf-dialog vf-sdialog', 'aria-labelledby': titleId });
        const buildSource = (): ColumnSource | null => {
            const type = sourceType.value as ColumnSource['type'];
            if (type === 'field') {
                if (!state.field) throw new Error('Pick the item field');
                return { type, field: state.field };
            }
            if (type === 'meta') {
                if (!state.meta) throw new Error('Name the metadata key');
                return { type, meta: state.meta };
            }
            if (type === 'count') {
                if (!state.task) throw new Error('Pick the task');
                return { type, task: state.task, cls: state.cls || null };
            }
            if (type === 'agreement') {
                if (state.agreement === 'field') {
                    if (!state.field) throw new Error('Pick the item field');
                    return { type, task: null, field: state.field } satisfies AgreementColumnSource;
                }
                if (!state.task) throw new Error('Pick the task');
                return { type, task: state.task, field: null } satisfies AgreementColumnSource;
            }
            if (type === 'aggregate') {
                if (!state.task) throw new Error('Pick the task');
                const op = state.op ?? 'count';
                const needsField = ['mean', 'sum', 'min', 'max', 'ratio'].includes(op);
                if (needsField && !state.attr) throw new Error('Pick the attribute to aggregate');
                return {
                    type, task: state.task, cls: state.cls || null, field: needsField ? state.attr ?? null : null, op,
                } satisfies AggregateColumnSource;
            }
            if (!state.task) throw new Error('Pick the task');
            const source: PredictionColumnSource = state.runId
                ? { type: 'prediction', task: state.task, stat: state.stat ?? 'max_confidence', run_id: state.runId }
                : { type: 'prediction', task: state.task, stat: state.stat ?? 'max_confidence' };
            return source;
        };
        const buildColumn = (): ColumnDoc | null => {
            try {
                const columnName = name.value.trim();
                if (!columnName) throw new Error('Name the column');
                const source = buildSource();
                if (!source) return null;
                const columnKey = key.value.trim();
                if (columnKey && !/^[a-z0-9][a-z0-9_-]{0,63}$/.test(columnKey)) {
                    throw new Error('The key is lowercase letters, digits, _ or -, starting with a letter or digit');
                }
                if (columnKey && BUILTIN_KEYS.has(columnKey)) {
                    throw new Error(`"${columnKey}" is a built-in column; choose another key`);
                }
                if (columnKey && columnKey !== column?.key && schema.columns.some((other) => other.key === columnKey)) {
                    throw new Error(`A column already uses the key "${columnKey}"`);
                }
                const out: ColumnDoc = {
                    key: columnKey || column?.key || '',
                    name: columnName,
                    source,
                    format: format.value ? format.value as ColumnFormat : null,
                    sortable: sortable.checked,
                    filterable: filterable.checked,
                    show_in_grid: inGrid.checked,
                    show_in_editor: inEditor.checked,
                };
                return out;
            } catch (error) {
                errorLine.textContent = errorText(error);
                errorLine.hidden = false;
                return null;
            }
        };

        const form = h('form', { class: 'vf-sdialog__form' },
            h('div', { class: 'vf-dialog__head' }, h('div', {},
                h('h2', { id: titleId }, isNew ? 'Add a column' : `Edit ${column?.name ?? column?.key}`),
                h('p', {}, 'Custom columns are computed from the project and kept up to date on every save.'))),
            h('div', { class: 'vf-sdialog__grid' },
                labelled('Name', name),
                labelled('Key', key, isNew ? 'Optional: derived from the name.' : 'The column key stays stable.'),
                labelled('Source', sourceType),
                sourceBox,
                labelled('Format', format, 'How the value is shown and sorted.'),
                labelled('Sortable', h('span', { class: 'vf-check-wrap' }, sortable)),
                labelled('Filterable', h('span', { class: 'vf-check-wrap' }, filterable)),
                labelled('Show in the grid', h('span', { class: 'vf-check-wrap' }, inGrid)),
                labelled('Show in the editor', h('span', { class: 'vf-check-wrap' }, inEditor))),
            errorLine);
        const save = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary' }, isNew ? 'Add column' : 'Save column');
        const cancel = h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close('') }, 'Cancel');
        form.append(h('div', { class: 'vf-modal-actions' }, cancel, save));
        dialog.append(form);
        dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(''); });
        let result: ColumnDoc | null = null;
        dialog.addEventListener('close', () => {
            dialog.remove();
            resolve(result);
        });
        form.addEventListener('submit', (event) => {
            event.preventDefault();
            const built = buildColumn();
            if (!built) return;
            result = built;
            dialog.close('ok');
        });
        document.body.append(dialog);
        renderSource();
        enhanceSelects(dialog);
        dialog.showModal();
        dialog.querySelector<HTMLElement>('input, button')?.focus();
    });
}

// ----------------------------------------------------------- skeleton dialog

function openSkeletonDialog(task: TaskDoc, className: string, current: unknown): Promise<JsonValue | null | undefined> {
    return new Promise((resolve) => {
        const area = h('textarea', { class: 'vf-input vf-mono', rows: '10', 'aria-label': 'Skeleton JSON', spellcheck: 'false' },
            current ? JSON.stringify(current, null, 2) : '');
        const error = h('p', { class: 'vf-flash vf-flash-error', role: 'alert', hidden: true });
        let result: JsonValue | null | undefined;
        const dialog = h('dialog', { class: 'vf-dialog vf-sdialog', 'aria-label': `Skeleton for ${className}` });
        const form = h('form', { class: 'vf-sdialog__form' },
            h('div', { class: 'vf-dialog__head' }, h('div', {},
                h('h2', {}, `Keypoint skeleton · ${className}`),
                h('p', {}, `Task ${task.name ?? task.key}. Joints in order, edges between indices and L/R flip pairs.`))),
            labelled('Skeleton JSON', area, 'Leave empty for no skeleton template.'),
            error);
        const save = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary' }, 'Save skeleton');
        const cancel = h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close('') }, 'Cancel');
        form.append(h('div', { class: 'vf-modal-actions' }, cancel, save));
        dialog.append(form);
        dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(''); });
        dialog.addEventListener('close', () => { dialog.remove(); resolve(result); });
        form.addEventListener('submit', (event) => {
            event.preventDefault();
            const text = area.value.trim();
            if (!text) { result = null; dialog.close('ok'); return; }
            try {
                result = JSON.parse(text) as JsonValue;
                dialog.close('ok');
            } catch {
                error.textContent = 'Skeleton JSON is not valid JSON';
                error.hidden = false;
            }
        });
        document.body.append(dialog);
        dialog.showModal();
        area.focus();
    });
}

// ------------------------------------------------------------------ rendering

function fieldSummary(defn: AttributeDef): string {
    const parts: string[] = [];
    if (defn.options?.length) parts.push(defn.options.join(', '));
    if (defn.required) parts.push('required');
    if (defn.group) parts.push(defn.group);
    if (defn.default !== undefined) parts.push(`default ${defaultToText(defn.default)}`);
    if (defn.default_from) parts.push(defn.default_from);
    if (defn.show_if) parts.push(`when ${defn.show_if.field} = ${String(defn.show_if.equals ?? defn.show_if.in)}`);
    if (defn.derive) parts.push(`from ${defn.derive.task} (${defn.derive.mode})`);
    return parts.join(' · ');
}

function renderFieldsOutline(): void {
    const host = requireId('fields-outline');
    if (!working) return;
    const doc = working;
    const itemRows = doc.fields.map((defn, index) => {
        const edit = h('button', {
            type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm',
            'aria-label': `Edit ${defn.key}`, 'data-tip': 'Edit field', 'data-tip-side': 'left',
            onclick: () => void editItemField(index),
        }, h('i', { class: 'fas fa-pen', 'aria-hidden': 'true' }));
        const remove = h('button', {
            type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm',
            'aria-label': `Remove ${defn.key}`, 'data-tip': 'Remove field', 'data-tip-side': 'left',
            onclick: () => {
                if (!options?.writer) return;
                doc.fields.splice(index, 1);
                for (const key of Object.keys(doc.field_weights ?? {})) {
                    if (key === defn.key) delete doc.field_weights![key];
                }
                markDirty();
            },
        }, h('i', { class: 'fas fa-trash', 'aria-hidden': 'true' }));
        const weight = h('input', {
            type: 'text', class: 'vf-input vf-outline-weight__input', inputmode: 'decimal',
            value: String(doc.field_weights?.[defn.key] ?? 1), 'aria-label': `Agreement weight for ${defn.key}`,
        });
        weight.addEventListener('change', () => {
            const value = Number(weight.value);
            if (!Number.isFinite(value) || value < 0) {
                weight.value = String(doc.field_weights?.[defn.key] ?? 1);
                return;
            }
            doc.field_weights ??= {};
            if (value === 1) delete doc.field_weights[defn.key];
            else doc.field_weights[defn.key] = value;
            markDirty();
        });
        return h('div', { class: 'vf-outline-row', 'data-field': defn.key },
            h('span', { class: 'vf-outline-badge' }, FIELD_TYPE_LABELS[defn.type] ?? defn.type),
            h('div', { class: 'vf-outline-main' },
                h('div', { class: 'vf-outline-title' },
                    h('strong', {}, attributeLabel(defn.key)),
                    h('code', { class: 'vf-outline-key' }, defn.key),
                    defn.required ? h('span', { class: 'vf-outline-pill vf-outline-pill--req' }, 'required') : null,
                    defn.hotkey ? keyCaps(hotkeyOf(defn) ?? '') : null),
                fieldSummary(defn) ? h('span', { class: 'vf-outline-summary' }, fieldSummary(defn)) : null,
                defn.description ? h('span', { class: 'vf-outline-desc' }, defn.description) : null),
            h('label', { class: 'vf-outline-weight' }, 'Weight', weight),
            edit, remove);
    });
    const sections: HTMLElement[] = [
        h('section', { class: 'vf-outline-section' },
            h('div', { class: 'vf-outline-head' },
                h('h4', {}, 'Item fields', h('span', { class: 'vf-ts__count' }, String(doc.fields.length))),
                h('span', { class: 'vf-hint' }, 'Typed data beside the annotations, on every item.')),
            itemRows.length ? h('div', { class: 'vf-outline-list' }, ...itemRows)
                : h('p', { class: 'vf-muted' }, 'No item fields yet. Add one for time of day, pick status, a count…')),
    ];
    const taskSections: HTMLElement[] = [];
    for (const task of doc.tasks) {
        const kind = isTimeline(task.type) ? 'Timeline' : annotationTypeUI(task.type).perItem ? 'Item' : 'Object';
        // A video's editor lists the classes of one task: the others' have no key to press.
        const active = doc.tasks.filter(({ archived }) => !archived);
        const listed = options?.media !== 'video' || task === (active.find(({ type }) => !isTimeline(type)) ?? active[0]);
        const keys = new ClassKeys(task.classes.map((cls) => cls.name), keysOf(task));
        const classEls = task.classes.map((cls, classIndex) => {
            const shown = keys.keyFor(cls.name);
            const keyButton = listed ? h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost vf-outline-class-key', 'data-class-key': `${task.key}/${cls.name}`,
                'aria-label': `Change the key of ${cls.name}${shown ? `, now ${keyLabel(shown)}` : ''}`,
                'data-tip': cls.hotkey ? 'Its own key in the editor' : shown ? 'Its place in the list; press to give it a key of its own'
                    : 'Give it a key in the editor',
                onclick: () => void editClassKey(task, classIndex),
            }, ...shown ? [keyCaps(shown, { className: cls.hotkey ? '' : 'is-default' })]
                : [h('i', { class: 'fas fa-keyboard', 'aria-hidden': 'true' }), 'Key']) : null;
            const attrs = cls.attributes.map((defn, attrIndex) => {
                const edit = h('button', {
                    type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', 'aria-label': `Edit attribute ${defn.key} of ${cls.name}`,
                    'data-tip': 'Edit attribute', 'data-tip-side': 'left',
                    onclick: () => void editAttribute(task, classIndex, attrIndex),
                }, h('i', { class: 'fas fa-pen', 'aria-hidden': 'true' }));
                const remove = h('button', {
                    type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', 'aria-label': `Remove attribute ${defn.key} of ${cls.name}`,
                    'data-tip': 'Remove attribute', 'data-tip-side': 'left',
                    onclick: () => {
                        if (!options?.writer) return;
                        working!.tasks[doc.tasks.indexOf(task)]!.classes[classIndex]!.attributes.splice(attrIndex, 1);
                        markDirty();
                    },
                }, h('i', { class: 'fas fa-trash', 'aria-hidden': 'true' }));
                return h('div', { class: 'vf-outline-attr', 'data-attr': defn.key },
                    h('span', { class: 'vf-outline-badge vf-outline-badge--sm' }, FIELD_TYPE_LABELS[defn.type] ?? defn.type),
                    h('div', { class: 'vf-outline-main' },
                        h('div', { class: 'vf-outline-title' },
                            h('strong', {}, attributeLabel(defn.key)),
                            h('code', { class: 'vf-outline-key' }, defn.key),
                            defn.hotkey ? keyCaps(hotkeyOf(defn) ?? '') : null),
                        fieldSummary(defn) ? h('span', { class: 'vf-outline-summary' }, fieldSummary(defn)) : null),
                    edit, remove);
            });
            const addAttr = h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost',
                'aria-label': `Add attribute to ${cls.name}`,
                onclick: () => void addAttribute(task, classIndex),
            }, h('i', { class: 'fas fa-plus', 'aria-hidden': 'true' }), 'Attribute');
            const skeletonText = cls.skeleton
                ? `Skeleton ${cls.skeleton.name} · ${cls.skeleton.points.length} joints`
                : task.type === 'keypoints' ? 'No skeleton template' : null;
            const skeletonButton = task.type === 'keypoints' ? h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost',
                'aria-label': `Edit skeleton for ${cls.name}`,
                onclick: () => void editSkeleton(task, classIndex),
            }, h('i', { class: 'fas fa-bone', 'aria-hidden': 'true' }), 'Skeleton') : null;
            const removeClass = h('button', {
                type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm',
                'aria-label': `Remove class ${cls.name} from ${task.name ?? task.key}`,
                'data-tip': 'Remove class', 'data-tip-side': 'left',
                onclick: () => {
                    if (!options?.writer) return;
                    working!.tasks[doc.tasks.indexOf(task)]!.classes.splice(classIndex, 1);
                    markDirty();
                },
            }, h('i', { class: 'fas fa-trash', 'aria-hidden': 'true' }));
            return h('div', { class: 'vf-outline-class', 'data-class': cls.name },
                h('div', { class: 'vf-outline-class-head' },
                    h('strong', {}, cls.name),
                    skeletonText ? h('span', { class: 'vf-outline-summary' }, skeletonText) : null,
                    h('span', { class: 'vf-outline-spacer' }),
                    keyButton, skeletonButton, addAttr, removeClass),
                attrs.length ? h('div', { class: 'vf-outline-attrs' }, ...attrs) : h('span', { class: 'vf-muted ' }, 'No attributes'));
        });
        const addClass = h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm', 'aria-label': `Add class to ${task.name ?? task.key}`,
            onclick: () => void addClassToTask(task),
        }, h('i', { class: 'fas fa-plus', 'aria-hidden': 'true' }), 'Class');
        const taskWeight = h('input', {
            type: 'text', class: 'vf-input vf-outline-weight__input', inputmode: 'decimal',
            value: String(task.agreement_weight ?? 1), 'aria-label': `Agreement weight for ${task.name ?? task.key}`,
        });
        taskWeight.addEventListener('change', () => {
            const value = Number(taskWeight.value);
            if (!Number.isFinite(value) || value < 0) {
                taskWeight.value = String(task.agreement_weight ?? 1);
                return;
            }
            const target = working!.tasks.find((candidate) => candidate.key === task.key);
            if (!target) return;
            if (value === 1) delete target.agreement_weight;
            else target.agreement_weight = value;
            markDirty();
        });
        taskSections.push(h('div', { class: 'vf-outline-task', 'data-task': task.key },
            h('div', { class: 'vf-outline-task-head' },
                h('i', { class: annotationTypeUI(task.type).icon, 'aria-hidden': 'true' }),
                h('strong', {}, task.name ?? task.key),
                h('code', { class: 'vf-outline-key' }, task.key),
                h('span', { class: 'vf-outline-pill' }, kind),
                h('span', { class: 'vf-outline-spacer' }),
                h('label', { class: 'vf-outline-weight' }, 'Weight', taskWeight),
                addClass),
            ...classEls));
    }
    sections.push(h('section', { class: 'vf-outline-section' },
        h('div', { class: 'vf-outline-head' },
            h('h4', {}, 'Classes, attributes and skeletons'),
            h('span', { class: 'vf-hint' }, 'Per task, from the annotation types.')),
        ...taskSections));
    host.replaceChildren(...sections);
}

async function editItemField(index: number): Promise<void> {
    if (!working || !options) return;
    if (!options.writer) return;
    const defn = working.fields[index];
    const siblings = working.fields.filter((_, at) => at !== index);
    const updated = await openFieldDialog({
        title: `Edit field · ${attributeLabel(defn.key)}`,
        defn,
        mode: 'item',
        video: options.media === 'video',
        siblings,
        tasks: working.tasks,
    });
    if (updated) {
        const oldKey = working.fields[index].key;
        working.fields[index] = updated;
        if (oldKey !== updated.key) {
            if (working.field_weights && oldKey in working.field_weights) {
                working.field_weights[updated.key] = working.field_weights[oldKey];
                delete working.field_weights[oldKey];
            }
            for (const column of working.columns) {
                if (column.source.type === 'field' && column.source.field === oldKey) column.source.field = updated.key;
            }
            for (const defn of working.fields) {
                if (defn.show_if?.field === oldKey) defn.show_if = { ...defn.show_if, field: updated.key };
            }
        }
        markDirty();
    }
}

async function addField(): Promise<void> {
    if (!working || !options || !options.writer) return;
    const updated = await openFieldDialog({
        title: 'Add an item field',
        defn: { key: '', type: 'text' },
        mode: 'item',
        video: options.media === 'video',
        siblings: working.fields,
        tasks: working.tasks,
    });
    if (updated) {
        working.fields.push(updated);
        markDirty();
    }
}

async function editAttribute(task: TaskDoc, classIndex: number, attrIndex: number): Promise<void> {
    if (!working || !options || !options.writer) return;
    const cls = task.classes[classIndex];
    const defn = cls.attributes[attrIndex];
    const siblings = cls.attributes.filter((_, at) => at !== attrIndex);
    const updated = await openFieldDialog({
        title: `Edit attribute · ${attributeLabel(defn.key)}`,
        defn,
        mode: 'attribute',
        video: options.media === 'video',
        siblings,
        tasks: working.tasks,
    });
    if (updated) {
        cls.attributes[attrIndex] = updated;
        markDirty();
    }
}

async function addAttribute(task: TaskDoc, classIndex: number): Promise<void> {
    if (!working || !options || !options.writer) return;
    const cls = task.classes[classIndex];
    const updated = await openFieldDialog({
        title: `Add an attribute to ${cls.name}`,
        defn: { key: '', type: 'select', options: [] },
        mode: 'attribute',
        video: options.media === 'video',
        siblings: cls.attributes,
        tasks: working.tasks,
    });
    if (updated) {
        cls.attributes.push(updated);
        markDirty();
    }
}

const keysOf = (task: TaskDoc): Record<string, ClassSchema> => Object.fromEntries(task.classes.map((cls) =>
    [cls.name, { name: cls.name, attributes: cls.attributes, skeleton: cls.skeleton ?? null, hotkey: cls.hotkey }]));

/** Record a class's key; the server checks it against the other classes, the fields and the editor's actions. */
async function editClassKey(task: TaskDoc, classIndex: number): Promise<void> {
    if (!working || !options?.writer) return;
    const { project, media } = options;
    const cls = task.classes[classIndex];
    const done = await recordKey({
        title: `Key of ${cls.name}`,
        body: 'A letter or a digit from 1 to 9, alone or with Shift. Every annotator of the project gets it.',
        current: cls.hotkey ?? null,
        save: async (combo) => {
            const before = cls.hotkey;
            cls.hotkey = combo;
            try {
                await api.schema.update(project, { document: documentToSave(working!, media), dry_run: true });
            } catch (error) {
                cls.hotkey = before;
                throw error;
            }
        },
    });
    if (done) markDirty();
}

async function editSkeleton(task: TaskDoc, classIndex: number): Promise<void> {
    if (!working || !options || !options.writer) return;
    const cls = task.classes[classIndex];
    const result = await openSkeletonDialog(task, cls.name, cls.skeleton ?? null);
    if (result !== undefined) {
        cls.skeleton = result as unknown as TaskDoc['classes'][number]['skeleton'];
        if (!cls.skeleton) delete cls.skeleton;
        markDirty();
    }
}

async function addClassToTask(task: TaskDoc): Promise<void> {
    if (!working || !options || !options.writer) return;
    const name = await vfPrompt({
        title: `Add a class to ${task.name ?? task.key}`,
        label: 'Class name',
        validate: (value) => {
            if (!value) return 'Name the class';
            if (task.classes.some((cls) => cls.name === value)) return 'This task already has that class';
            return null;
        },
    });
    if (!name) return;
    task.classes.push({ name, attributes: [], skeleton: null });
    markDirty();
}

function renderColumns(): void {
    const body = requireId('columns-table-body');
    if (!working) return;
    const rows = working.columns.map((column, index) => {
        const fmt = column.format ?? resolveFormat(column, working!.fields);
        const edit = h('button', {
            type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', 'aria-label': `Edit column ${column.name}`,
            'data-tip': 'Edit column', 'data-tip-side': 'left',
            onclick: () => void editColumn(index),
        }, h('i', { class: 'fas fa-pen', 'aria-hidden': 'true' }));
        const remove = h('button', {
            type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', 'aria-label': `Remove column ${column.name}`,
            'data-tip': 'Remove column', 'data-tip-side': 'left',
            onclick: () => void removeColumn(index),
        }, h('i', { class: 'fas fa-trash', 'aria-hidden': 'true' }));
        const yes = (value: boolean) => h('span', { class: value ? 'vf-col-yes' : 'vf-col-no' },
            h('span', { class: 'vf-sr-only' }, value ? 'Yes' : 'No'),
            h('i', { class: `fas ${value ? 'fa-check' : 'fa-minus'}`, 'aria-hidden': 'true' }));
        return h('tr', { 'data-column': column.key },
            h('td', {},
                h('strong', {}, column.name),
                h('code', { class: 'vf-outline-key' }, column.key)),
            h('td', {}, sourceLabel(column.source, working!)),
            h('td', {}, fmt),
            h('td', {}, yes(column.sortable !== false)),
            h('td', {}, yes(column.filterable !== false)),
            h('td', {}, yes(column.show_in_grid !== false)),
            h('td', {}, yes(column.show_in_editor === true)),
            h('td', { class: 'vf-col-actions' }, edit, remove));
    });
    body.replaceChildren(...(rows.length ? rows : [h('tr', {}, h('td', { colspan: '8', class: 'vf-muted' },
        'No custom columns yet. Add up to 10 counts, agreements, aggregates, predictions, metadata keys or item fields.'))]));
    requireId('columns-count').textContent = `${working.columns.length} of ${MAX_COLUMNS}`;
    const left = MAX_COLUMNS - working.columns.length;
    const leftNote = document.getElementById('columns-left');
    if (leftNote) leftNote.textContent = left > 0 ? `${left} left` : 'Full';
    updateStatus();
}

async function editColumn(index: number): Promise<void> {
    if (!working || !options || !options.writer) return;
    const updated = await openColumnDialog(working, working.columns[index]);
    if (updated) {
        working.columns[index] = updated;
        markDirty();
    }
}

async function addColumn(): Promise<void> {
    if (!working || !options || !options.writer) return;
    if (working.columns.length >= MAX_COLUMNS) {
        flash(feedback(), `A project has at most ${MAX_COLUMNS} custom columns.`, 'error');
        return;
    }
    const updated = await openColumnDialog(working, null);
    if (updated) {
        const key = updated.key || slug(updated.name);
        if (BUILTIN_KEYS.has(key)) {
            flash(feedback(), `"${key}" is a built-in column; choose another key in the column dialog.`, 'error');
            return;
        }
        if (working.columns.some((column) => column.key === key)) {
            flash(feedback(), `A column already uses the key "${key}". Choose another key.`, 'error');
            return;
        }
        working.columns.push({ ...updated, key });
        markDirty();
    }
}

function slug(name: string): string {
    return name.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
        .replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 64) || 'column';
}

async function removeColumn(index: number): Promise<void> {
    if (!working || !options || !options.writer) return;
    const column = working.columns[index];
    const sure = await vfConfirm({
        title: `Remove the ${column.name} column?`,
        body: 'Its stored values go with it when you save. Sorting and filtering by it stop working too.',
        confirm: 'Remove column',
        danger: true,
    });
    if (!sure) return;
    working.columns.splice(index, 1);
    markDirty();
}

function renderVersions(): void {
    const list = requireId('schema-history-list');
    const count = document.getElementById('schema-version-count');
    if (count) count.textContent = String(versions.length);
    list.replaceChildren(...[...versions].reverse().map((version) => {
        const when = version.created_at ? new Date(version.created_at).toLocaleString() : '';
        const view = version.current ? null : h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', 'aria-label': `View version ${version.version}`,
            onclick: () => void viewVersion(version.version),
        }, 'View');
        return h('li', { class: version.current ? 'is-current' : '', 'data-version': String(version.version) },
            h('div', { class: 'vf-version-main' },
                h('strong', {}, `Version ${version.version}`),
                version.current ? h('span', { class: 'vf-outline-pill' }, 'current') : null,
                h('span', { class: 'vf-muted' }, when),
                version.note ? h('span', { class: 'vf-version-note' }, version.note) : null),
            h('span', { class: 'vf-outline-summary' },
                `${version.tasks} task${version.tasks === 1 ? '' : 's'} · ${version.fields} field${version.fields === 1 ? '' : 's'} · ${version.columns} column${version.columns === 1 ? '' : 's'}`),
            view);
    }));
}

async function viewVersion(version: number): Promise<void> {
    if (!options || !saved) return;
    try {
        const snapshot = await api.schema.get(options.project, version);
        viewingVersion = version;
        jsonText = JSON.stringify(snapshot, null, 2);
        setTab('json');
        const area = requireId<HTMLTextAreaElement>('schema-json');
        area.value = jsonText;
        area.readOnly = true;
        const banner = requireId('schema-version-banner');
        banner.hidden = false;
        banner.replaceChildren(
            h('span', {}, `Viewing version ${version} (read-only).`),
            h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm', onclick: () => exitVersionView(),
            }, 'Back to the current schema'));
        flash(feedback(), `Showing version ${version}.`, 'note');
        updateStatus();
    } catch (error) {
        errorFlash(error);
    }
}

function exitVersionView(): void {
    viewingVersion = null;
    const area = requireId<HTMLTextAreaElement>('schema-json');
    area.readOnly = false;
    const banner = requireId('schema-version-banner');
    banner.hidden = true;
    banner.replaceChildren();
    jsonText = working ? JSON.stringify(cleanDoc(working), null, 2) : '';
    area.value = jsonText;
    updateStatus();
}

function showJson(): void {
    const area = requireId<HTMLTextAreaElement>('schema-json');
    area.value = viewingVersion !== null ? jsonText : working ? JSON.stringify(cleanDoc(working), null, 2) : '{}';
    requireId('schema-json-error').hidden = true;
}

function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function normalizeDocument(raw: unknown): ProjectSchemaDocument {
    if (!isRecord(raw)) throw new Error('project.json must be an object');
    if (!Array.isArray(raw.tasks)) throw new Error('project.json needs a tasks list');
    if (!Array.isArray(raw.fields)) throw new Error('project.json needs a fields list');
    if (raw.columns !== undefined && !Array.isArray(raw.columns)) throw new Error('columns must be a list');
    if (raw.field_weights !== undefined && !isRecord(raw.field_weights)) {
        throw new Error('field_weights must be an object of field key to weight');
    }
    for (const field of raw.fields) {
        if (!isRecord(field) || typeof field.key !== 'string' || typeof field.type !== 'string') {
            throw new Error('Every item field needs a key and a type');
        }
        if (field.options !== undefined && !Array.isArray(field.options)) {
            throw new Error(`Field "${field.key}" options must be a list`);
        }
    }
    for (const column of (raw.columns ?? []) as unknown[]) {
        if (!isRecord(column) || typeof column.key !== 'string' || typeof column.name !== 'string') {
            throw new Error('Every column needs a key and a name');
        }
        if (!isRecord(column.source) || typeof column.source.type !== 'string') {
            throw new Error(`Column "${column.key}" needs a source with a type`);
        }
    }
    const tasks = raw.tasks.map((task, index) => {
        if (!isRecord(task) || typeof task.key !== 'string' || typeof task.type !== 'string') {
            throw new Error(`Task ${index + 1} needs a key and a type`);
        }
        if (task.classes !== undefined && !Array.isArray(task.classes)) {
            throw new Error(`Task "${task.key}" classes must be a list`);
        }
        const classes = ((task.classes ?? []) as unknown[]).map((cls, at) => {
            if (!isRecord(cls) || typeof cls.name !== 'string') {
                throw new Error(`Task "${task.key}" class ${at + 1} needs a name`);
            }
            if (cls.attributes !== undefined) {
                if (!Array.isArray(cls.attributes)) throw new Error(`Class "${cls.name}" attributes must be a list`);
                for (const attr of cls.attributes) {
                    if (!isRecord(attr) || typeof attr.key !== 'string' || typeof attr.type !== 'string') {
                        throw new Error(`Every attribute of "${cls.name}" needs a key and a type`);
                    }
                    if (attr.options !== undefined && !Array.isArray(attr.options)) {
                        throw new Error(`Attribute "${attr.key}" of "${cls.name}" options must be a list`);
                    }
                }
            }
            return { ...cls, attributes: (cls.attributes ?? []) as unknown[] };
        });
        return { ...task, classes };
    });
    const out: Record<string, unknown> = {
        ...raw,
        tasks,
        fields: raw.fields,
        columns: raw.columns ?? [],
        field_weights: raw.field_weights ?? {},
    };
    delete out.version;
    return out as unknown as ProjectSchemaDocument;
}

function parseJsonTab(): boolean {
    if (viewingVersion !== null) return true;
    const area = requireId<HTMLTextAreaElement>('schema-json');
    const text = area.value;
    const error = requireId('schema-json-error');
    try {
        working = normalizeDocument(JSON.parse(text));
        jsonText = text;
        error.hidden = true;
        return true;
    } catch (caught) {
        error.textContent = `Invalid JSON: ${errorText(caught)}`;
        error.hidden = false;
        return false;
    }
}

function activateTabView(next: 'builder' | 'json'): void {
    tab = next;
    requireId('schema-builder').hidden = next !== 'builder';
    requireId('schema-json-view').hidden = next !== 'json';
    for (const [id, name] of [['schema-tab-builder', 'builder'], ['schema-tab-json', 'json']] as const) {
        const button = requireId(id);
        button.classList.toggle('is-active', name === next);
        button.setAttribute('aria-selected', String(name === next));
    }
    updateStatus();
}

function setTab(next: 'builder' | 'json'): void {
    if (next === tab) return;
    if (tab === 'builder' && next === 'json') {
        showJson();
    } else if (tab === 'json' && next === 'builder') {
        if (!parseJsonTab()) return;
        exitVersionViewIfNeeded();
        renderBuilder();
    }
    activateTabView(next);
}

function exitVersionViewIfNeeded(): void {
    if (viewingVersion === null) return;
    exitVersionView();
}

function renderBuilder(): void {
    if (!working) return;
    const taskCount = document.getElementById('task-count');
    if (taskCount) taskCount.textContent = String(working.tasks.length);
    renderFieldsOutline();
    renderColumns();
    renderVersions();
    updateStatus();
}

function markDirty(): void {
    // Parse the JSON tab first when it is the active view, so builder edits build on it.
    if (tab === 'json' && !parseJsonTab()) return;
    if (viewingVersion !== null) exitVersionView();
    working = working ?? clone(saved ?? { tasks: [], fields: [], columns: [] });
    renderBuilder();
    flash(feedback(), 'Unsaved changes.', 'note');
    updateStatus();
}

// ------------------------------------------------------------------- saving

function askImpact(impact: SchemaImpact[], message: string): Promise<'archive' | 'map' | null> {
    return new Promise((resolve) => {
        let choice: 'archive' | 'map' = 'archive';
        const titleId = `vf-impact-${Date.now()}`;
        const dialog = h('dialog', { class: 'vf-dialog vf-sdialog vf-impact-dialog', 'aria-labelledby': titleId });
        const list = h('ul', { class: 'vf-impact-list' }, ...impact.map((item) => h('li', { 'data-kind': item.kind },
            h('strong', {}, item.kind.replace(/_/g, ' ')),
            ' · ', item.message,
            h('span', { class: 'vf-impact-count' }, `${item.affected} affected`))));
        const archive = h('button', {
            type: 'button', class: 'vf-strategy is-active', 'data-strategy': 'archive', 'aria-pressed': 'true',
            onclick: () => pick('archive'),
        }, h('strong', {}, 'Archive'), h('span', {}, 'Keep old values and archive removed or retyped tasks. Nothing is deleted now.'));
        const map = h('button', {
            type: 'button', class: 'vf-strategy', 'data-strategy': 'map', 'aria-pressed': 'false',
            onclick: () => pick('map'),
        }, h('strong', {}, 'Map'), h('span', {}, 'Drop or reconcile values that no longer fit the new schema, and remove data of removed tasks and classes.'));
        const confirm = h('button', { type: 'button', class: 'vf-btn vf-btn--primary' }, 'Apply with archive');
        const cancel = h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close('') }, 'Cancel');
        function pick(next: 'archive' | 'map'): void {
            choice = next;
            archive.classList.toggle('is-active', choice === 'archive');
            map.classList.toggle('is-active', choice === 'map');
            archive.setAttribute('aria-pressed', String(choice === 'archive'));
            map.setAttribute('aria-pressed', String(choice === 'map'));
            confirm.textContent = `Apply with ${choice}`;
        }
        confirm.addEventListener('click', () => dialog.close('ok'));
        const form = h('form', { class: 'vf-sdialog__form', method: 'dialog' },
            h('div', { class: 'vf-dialog__head' }, h('div', {},
                h('h2', { id: titleId }, 'Preview destructive changes'),
                h('p', {}, message))),
            list,
            h('p', { class: 'vf-hint' }, 'Choose how the existing data is handled:'),
            h('div', { class: 'vf-impact-strategies' }, archive, map),
            h('div', { class: 'vf-modal-actions' }, cancel, confirm));
        dialog.append(form);
        dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(''); });
        dialog.addEventListener('close', () => {
            dialog.remove();
            resolve(dialog.returnValue === 'ok' ? choice : null);
        });
        document.body.append(dialog);
        dialog.showModal();
        archive.focus();
    });
}

function applyResult(result: SchemaApplyResult): void {
    saved = clone(result.document);
    working = clone(result.document);
    viewingVersion = null;
    renderBuilder();
    if (tab === 'json') showJson();
    flash(feedback(), `Saved · version ${result.schema_version}`, 'ok');
    updateStatus();
    if (result.recompute_job_id) {
        const jobId = result.recompute_job_id;
        void api.jobs.get(jobId).then((job) => followJob(job, {
            noun: 'Recompute columns',
            icon: 'fa-table-columns',
            title: (status) => `Recomputing columns · ${Math.round(status.progress)}%`,
            done: () => ({ title: 'Columns recomputed' }),
            retry: () => { void saveSchema(); },
        })).catch((): undefined => undefined);
    }
    options?.onSaved?.();
    void loadVersions();
}

async function loadVersions(): Promise<void> {
    if (!options) return;
    try {
        versions = await api.schema.versions(options.project);
        renderVersions();
    } catch (error) {
        console.error('Could not load the schema versions:', error);
    }
}

/** The document as the server takes it: its read-only media and setup must match the project's. */
function documentToSave(doc: ProjectSchemaDocument, media: Media): ProjectSchemaDocument {
    const document = cleanDoc(doc);
    document.media = media;
    document.setup_type = saved?.setup_type ?? null;
    if (document.setup_type === null) delete document.setup_type;
    return document;
}

async function saveSchema(confirm = false, strategy?: 'archive' | 'map'): Promise<void> {
    if (!working || !options || !options.writer || busy) return;
    if (viewingVersion !== null) {
        flash(feedback(), 'Go back to the current schema before saving.', 'error');
        return;
    }
    if (tab === 'json' && !parseJsonTab()) return;
    const document = documentToSave(working, options.media);
    busy = true;
    updateStatus();
    try {
        const result = await api.schema.update(options.project, {
            document, confirm, ...(strategy ? { strategy } : {}),
        });
        applyResult(result);
        busy = false;
        updateStatus();
        return;
    } catch (error) {
        if (error instanceof ApiError && error.status === 409 && error.context?.requires_confirmation) {
            busy = false;
            updateStatus();
            const impact = Array.isArray(error.context.impact) ? error.context.impact as SchemaImpact[] : [];
            const choice = await askImpact(impact, error.message);
            if (choice) await saveSchema(true, choice);
            return;
        }
        errorFlash(error);
        notifyError('Could not save the schema', error);
    } finally {
        busy = false;
        updateStatus();
    }
}

// ------------------------------------------------------------------ dialogs

function openTemplateDialog(): void {
    if (!working || !options) return;
    const titleId = `vf-template-${Date.now()}`;
    const name = h('input', { type: 'text', class: 'vf-input', value: options.project, 'aria-label': 'Template name', maxlength: '120', required: true });
    const description = h('textarea', { class: 'vf-input', rows: '3', maxlength: '1000', 'aria-label': 'Description', placeholder: 'What is this starting point for?' });
    const errorLine = h('p', { class: 'vf-flash vf-flash-error', role: 'alert', hidden: true });
    const dialog = h('dialog', { class: 'vf-dialog vf-sdialog', 'aria-labelledby': titleId });
    const save = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary' }, 'Save template');
    const cancel = h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close() }, 'Cancel');
    const form = h('form', { class: 'vf-sdialog__form' },
        h('div', { class: 'vf-dialog__head' }, h('div', {},
            h('h2', { id: titleId }, 'Save as template'),
            h('p', {}, 'Anyone in your organisation can start a new project from it on the new-project page.'))),
        h('div', { class: 'vf-sdialog__grid' },
            labelled('Name', name), labelled('Description', description)),
        errorLine,
        h('div', { class: 'vf-modal-actions' }, cancel, save));
    dialog.append(form);
    dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(); });
    dialog.addEventListener('close', () => dialog.remove());
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        errorLine.hidden = true;
        const templateName = name.value.trim();
        if (!templateName) {
            errorLine.textContent = 'Name the template';
            errorLine.hidden = false;
            return;
        }
        save.disabled = true;
        try {
            const doc = cleanDoc(working!);
            doc.media = options!.media;
            delete doc.setup_type;
            const created = await api.templates.create({
                name: templateName, description: description.value.trim(), document: doc,
            });
            dialog.close();
            notify({ tone: 'ok', title: `Saved the "${created.name}" template` });
        } catch (error) {
            errorLine.textContent = errorText(error);
            errorLine.hidden = false;
            notifyError('Could not save the template', error);
        } finally {
            save.disabled = false;
        }
    });
    document.body.append(dialog);
    dialog.showModal();
    name.focus();
}

function projectMedia(setupType: string): Media {
    if (setupType.includes('Video')) return 'video';
    return setupType === '3D Scene' ? 'scene' : 'image';
}

async function openCopyDialog(): Promise<void> {
    if (!working || !options || !options.writer) return;
    let projects: Array<{ name: string; setup_type: string }> = [];
    try {
        const all = await api.projects.list();
        projects = all.filter((project) => project.name !== options!.project
            && projectMedia(project.setup_type) === options!.media);
    } catch (error) {
        notifyError('Could not list the projects', error);
        return;
    }
    const titleId = `vf-copy-${Date.now()}`;
    const select = fieldSelect('Source project',
        projects.length ? projects.map((project) => [project.name, project.name] as [string, string]) : [['', 'No other project has this media']],
        projects[0]?.name ?? '');
    const errorLine = h('p', { class: 'vf-flash vf-flash-error', role: 'alert', hidden: true });
    const dialog = h('dialog', { class: 'vf-dialog vf-sdialog', 'aria-labelledby': titleId });
    const apply = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary', disabled: !projects.length }, 'Copy schema');
    const cancel = h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close() }, 'Cancel');
    const form = h('form', { class: 'vf-sdialog__form' },
        h('div', { class: 'vf-dialog__head' }, h('div', {},
            h('h2', { id: titleId }, 'Copy from a project'),
            h('p', {}, 'Replaces this project\'s tasks, fields and columns in the editor. Nothing changes until you save.'))),
        h('div', { class: 'vf-sdialog__grid' }, labelled('Project', select)),
        errorLine,
        h('div', { class: 'vf-modal-actions' }, cancel, apply));
    dialog.append(form);
    dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(); });
    dialog.addEventListener('close', () => dialog.remove());
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const source = select.value;
        if (!source) return;
        apply.disabled = true;
        try {
            const sourceDoc = await api.schema.get(source);
            if (tab === 'json') parseJsonTab();
            working = {
                media: options!.media,
                setup_type: saved?.setup_type ?? null,
                tasks: clone(sourceDoc.tasks),
                fields: clone(sourceDoc.fields),
                columns: clone(sourceDoc.columns),
                field_weights: clone(sourceDoc.field_weights ?? {}),
            };
            dialog.close();
            exitVersionViewIfNeeded();
            activateTabView('builder');
            renderBuilder();
            flash(feedback(), `Copied the schema from ${source}. Review it, then save.`, 'note');
            updateStatus();
        } catch (error) {
            errorLine.textContent = errorText(error);
            errorLine.hidden = false;
        } finally {
            apply.disabled = false;
        }
    });
    document.body.append(dialog);
    enhanceSelects(dialog);
    dialog.showModal();
    dialog.querySelector<HTMLElement>('.vf-sel__btn, button')?.focus();
}

function exportJson(): void {
    if (!working) return;
    const doc = cleanDoc(working);
    doc.media = options?.media;
    if (saved?.setup_type) doc.setup_type = saved.setup_type;
    const blob = new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'project.json';
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 30_000);
}

async function importJsonFile(file: File): Promise<void> {
    try {
        const text = await file.text();
        const parsed = normalizeDocument(JSON.parse(text));
        working = {
            media: options?.media,
            setup_type: saved?.setup_type ?? null,
            tasks: parsed.tasks,
            fields: parsed.fields,
            columns: parsed.columns ?? [],
            field_weights: parsed.field_weights ?? {},
        };
        exitVersionViewIfNeeded();
        activateTabView('builder');
        renderBuilder();
        flash(feedback(), `Imported ${file.name}. Review it, then save.`, 'note');
        updateStatus();
    } catch (error) {
        errorFlash(error);
        notifyError('Could not import project.json', error);
    }
}

// ---------------------------------------------------------------------- init

export async function initProjectSchema(config: ProjectSchemaOptions): Promise<void> {
    options = config;
    const tabBuilder = requireId('schema-tab-builder');
    const tabJson = requireId('schema-tab-json');
    tabBuilder.addEventListener('click', () => setTab('builder'));
    tabJson.addEventListener('click', () => setTab('json'));
    requireId('schema-save').addEventListener('click', () => void saveSchema());
    requireId('schema-template').addEventListener('click', () => openTemplateDialog());
    requireId('schema-export').addEventListener('click', () => {
        if (tab === 'json' && !parseJsonTab()) return;
        exportJson();
    });
    const importFile = requireId<HTMLInputElement>('schema-import-file');
    requireId('schema-import').addEventListener('click', () => importFile.click());
    importFile.addEventListener('change', () => {
        const file = importFile.files?.[0];
        importFile.value = '';
        if (file) void importJsonFile(file);
    });
    requireId('schema-copy').addEventListener('click', () => void openCopyDialog());
    requireId('field-add').addEventListener('click', () => void addField());
    requireId('column-add').addEventListener('click', () => void addColumn());
    for (const button of [requireId('schema-tab-builder'), requireId('schema-tab-json')]) {
        if (!options.writer) button.classList.add('is-disabled');
    }
    try {
        const [doc, list, runs] = await Promise.all([
            api.schema.get(config.project),
            api.schema.versions(config.project).catch((): SchemaVersionOut[] => []),
            api.runs.list(config.project, { limit: 200 }).catch((): PredictionRunOut[] => []),
        ]);
        columnRuns = runs;
        saved = clone(doc);
        working = clone(doc);
        versions = list;
        renderBuilder();
        showJson();
    } catch (error) {
        errorFlash(error);
    }
}

/**
 * The server's tasks, with the edits not saved yet: `mine` came from `before`,
 * and `fresh` is what another card has made of it since. Which classes there
 * are, and their order, follow the server.
 */
function rebaseTasks(mine: TaskDoc[], before: TaskDoc[], fresh: TaskDoc[]): TaskDoc[] {
    const same = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b);
    const gone = before.filter((task) => !fresh.some((f) => f.key === task.key)).map((task) => task.key);
    const added = fresh.filter((task) => !before.some((b) => b.key === task.key) && !mine.some((m) => m.key === task.key));
    return [...mine.filter((task) => !gone.includes(task.key)), ...added].map((task) => {
        const was = before.find((b) => b.key === task.key);
        const now = fresh.find((f) => f.key === task.key);
        if (!was || !now || same(task, was)) return clone(now ?? task);
        const theirs = now.classes.flatMap((cls) => {
            const edited = task.classes.find((c) => c.name === cls.name);
            const old = was.classes.find((c) => c.name === cls.name);
            if (!edited) return old ? [] : [cls];
            return [same(edited, old) ? cls : edited];
        });
        const unsaved = task.classes.filter((c) => !was.classes.some((w) => w.name === c.name)
            && !theirs.some((t) => t.name === c.name));
        return { ...clone(task), classes: clone([...theirs, ...unsaved]) };
    });
}

let refreshes = 0;

/** Reload the schema after a task/class change made through another card. */
export async function refreshProjectSchema(): Promise<void> {
    if (!options) return;
    try {
        const asked = ++refreshes;
        const fresh = await api.schema.get(options.project);
        if (asked !== refreshes) return;  // a later change is on its way
        working = saved && working && isDirty()
            ? { ...working, tasks: rebaseTasks(working.tasks, saved.tasks, fresh.tasks) }
            : clone(fresh);
        saved = clone(fresh);
        renderBuilder();
        if (tab === 'json' && viewingVersion === null) {
            const area = requireId<HTMLTextAreaElement>('schema-json');
            // Keep unparsed edits typed in the JSON tab instead of overwriting them.
            if (area.value === jsonText) {
                jsonText = JSON.stringify(cleanDoc(working!), null, 2);
                area.value = jsonText;
            }
        }
        void loadVersions();
    } catch (error) {
        console.error('Could not reload the schema:', error);
    }
}
