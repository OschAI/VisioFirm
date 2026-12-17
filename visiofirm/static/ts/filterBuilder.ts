import { h, initPopover, requireId } from './dom.js';
import { initSelects } from './ui/select.js';
import { enhanceStepper } from './ui/stepper.js';
import { dateRange, type DateSpan } from './ui/daterange.js';
import type { FilterGroup, FilterRule, ProjectSchemaDocument } from './types.js';

/**
 * The image browser's structured filter builder.
 *
 * Rules combine with AND/OR groups (nested one level or more) over class,
 * attribute, tag, annotator, reviewer, status, stage, confidence, agreement,
 * comments, size, origin, updated range, similarity, split, item fields and
 * metadata. Applying writes the tree to the URL and the saved grid view, and
 * the grid reloads through `filter=`.
 */

export interface FilterBuilder {
    setSchema(schema: ProjectSchemaDocument): void;
    setTree(tree: FilterGroup | null): void;
    getTree(): FilterGroup | null;
    refresh(): void;
}

type Row = FilterRule | FilterGroup;
const isGroup = (node: Row): node is FilterGroup => 'rules' in node;

const RULE_FIELDS: Array<[string, string]> = [
    ['class', 'Class'],
    ['attribute', 'Attribute'],
    ['tag', 'Tag'],
    ['annotator', 'Annotator'],
    ['reviewer', 'Reviewer'],
    ['status', 'Status'],
    ['stage', 'Stage'],
    ['confidence', 'Confidence'],
    ['agreement', 'Agreement'],
    ['comments', 'Comments'],
    ['size', 'Size'],
    ['origin', 'Origin'],
    ['updated', 'Updated'],
    ['similarity', 'Similarity'],
    ['split', 'Split'],
    ['field', 'Item field'],
    ['meta', 'Metadata'],
];

const OPS: Record<string, Array<[string, string]>> = {
    class: [['eq', 'is'], ['ne', 'is not']],
    attribute: [['eq', 'equals'], ['ne', 'is not'], ['exists', 'exists']],
    tag: [['has', 'has tag'], ['eq', 'equals'], ['ne', 'is not']],
    annotator: [['eq', 'is'], ['ne', 'is not']],
    reviewer: [['eq', 'is'], ['ne', 'is not']],
    status: [['eq', 'is'], ['ne', 'is not']],
    stage: [['eq', 'is'], ['ne', 'is not']],
    confidence: [['gte', '≥'], ['gt', '>'], ['lte', '≤'], ['lt', '<'], ['eq', '='], ['between', 'between']],
    agreement: [['gte', '≥'], ['lte', '≤'], ['eq', '='], ['between', 'between']],
    comments: [['gte', 'at least'], ['lte', 'at most'], ['eq', 'exactly'], ['exists', 'has any']],
    size: [['gte', '≥'], ['lte', '≤'], ['between', 'between'], ['eq', '=']],
    origin: [['contains', 'contains'], ['eq', 'matches']],
    updated: [['between', 'between']],
    similarity: [['eq', 'similar to']],
    split: [['eq', 'is'], ['ne', 'is not']],
    field: [['eq', 'equals'], ['ne', 'is not'], ['has', 'has value'], ['contains', 'contains'], ['gte', '≥'], ['lte', '≤'], ['exists', 'exists']],
    meta: [['eq', 'equals'], ['contains', 'contains'], ['exists', 'exists']],
};

const STATUSES: Array<[string, string]> = [['done', 'Annotated'], ['pre_annotated', 'To review'], ['unannotated', 'Not annotated']];
const STAGES: Array<[string, string]> = [
    ['new', 'New'], ['in_progress', 'In progress'], ['submitted', 'Submitted'],
    ['in_review', 'In review'], ['rework', 'Rework'], ['done', 'Done'],
];
const DIMENSIONS: Array<[string, string]> = [
    ['width', 'Width'], ['height', 'Height'], ['area', 'Area (pixels)'],
    ['min_side', 'Shorter side'], ['max_side', 'Longer side'],
];
const SIM_MODES: Array<[string, string]> = [['image', 'Example image'], ['text', 'Text description']];

function dayIso(date: Date): string {
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    return `${date.getFullYear()}-${month}-${day}`;
}

function selectOf(options: Array<[string, string]>, value: string, label: string, onChange: (value: string) => void): HTMLSelectElement {
    const select = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': label });
    for (const [optionValue, optionLabel] of options) {
        select.append(new Option(optionLabel, optionValue, false, optionValue === value));
    }
    select.addEventListener('change', () => onChange(select.value));
    return select;
}

function textInput(value: string, placeholder: string, label: string, onInput: (value: string) => void): HTMLInputElement {
    const input = h('input', { type: 'text', class: 'vf-input', placeholder, 'aria-label': label });
    input.value = value;
    input.addEventListener('input', () => onInput(input.value));
    return input;
}

function numberInput(value: number | string, label: string, onInput: (value: number) => void): HTMLInputElement {
    const input = h('input', {
        type: 'text', class: 'vf-input', 'data-stepper': 'sm', inputmode: 'decimal', 'aria-label': label,
    });
    input.value = String(value);
    input.addEventListener('input', () => {
        const number = Number(input.value);
        if (input.value.trim() !== '' && Number.isFinite(number)) onInput(number);
    });
    return input;
}

interface SchemaIndex {
    classes: string[];
    attributes: Array<[string, string]>;
    fields: Array<[string, string]>;
    fieldTypes: Map<string, string>;
}

function indexSchema(schema: ProjectSchemaDocument | null): SchemaIndex {
    const classes = new Set<string>();
    const attributes = new Set<string>();
    for (const task of schema?.tasks ?? []) {
        for (const cls of task.classes ?? []) {
            classes.add(cls.name);
            for (const attr of cls.attributes ?? []) attributes.add(attr.key);
        }
    }
    const fields = (schema?.fields ?? []).map((field): [string, string] => [field.key, field.key]);
    const fieldTypes = new Map((schema?.fields ?? []).map((field) => [field.key, field.type]));
    return {
        classes: [...classes],
        attributes: [...attributes].map((key): [string, string] => [key, key]),
        fields,
        fieldTypes,
    };
}

function defaultRule(key: string, schema: SchemaIndex): FilterRule {
    const today = new Date();
    const weekAgo = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 6);
    switch (key) {
        case 'class': return { key, op: 'eq', value: schema.classes[0] ?? '' };
        case 'attribute': return { key, op: 'eq', name: schema.attributes[0]?.[0] ?? '', value: '' };
        case 'tag': return { key, op: 'has', value: '' };
        case 'annotator': case 'reviewer': return { key, op: 'eq', value: '' };
        case 'status': return { key, op: 'eq', value: 'done' };
        case 'stage': return { key, op: 'eq', value: 'submitted' };
        case 'confidence': return { key, op: 'gte', value: 0.5 };
        case 'agreement': return { key, op: 'gte', value: 0.5, target: 'agreement' };
        case 'comments': return { key, op: 'gte', value: 1 };
        case 'size': return { key, op: 'gte', dimension: 'width', value: 64 };
        case 'origin': return { key, op: 'contains', value: 'model' };
        case 'updated': return { key, op: 'between', value: [dayIso(weekAgo), dayIso(today)] };
        case 'similarity': return { key, op: 'eq', image: '', min_score: 0.3 };
        case 'split': return { key, op: 'eq', value: 'train' };
        case 'field': {
            const name = schema.fields[0]?.[0] ?? '';
            return { key, op: schema.fieldTypes.get(name) === 'multi' ? 'has' : 'eq', name, value: '' };
        }
        case 'meta': return { key, op: 'eq', name: '', value: '' };
        default: return { key, op: 'eq', value: '' };
    }
}

function pruneNode(node: Row, errors: string[]): Row | null {
    if (isGroup(node)) {
        const rules = node.rules.map((child) => pruneNode(child, errors)).filter((child): child is Row => child !== null);
        if (!rules.length) return null;
        if (node.op === 'not') {
            const inner: Row = rules.length === 1 ? rules[0] : { op: 'and', rules };
            return { op: 'not', rules: [inner] };
        }
        return { op: node.op, rules };
    }
    const rule = { ...node } as FilterRule;
    const key = rule.key;
    if (key === 'similarity') {
        const imageMode = rule.image !== undefined;
        const value = (imageMode ? rule.image : rule.text)?.trim() ?? '';
        if (!value) {
            errors.push('A similarity rule needs an image filename or a text description.');
            return null;
        }
        const clean: FilterRule = { key, op: 'eq', min_score: rule.min_score ?? 0.3 };
        if (imageMode) clean.image = value;
        else clean.text = value;
        return clean;
    }
    if (key === 'attribute' || key === 'field' || key === 'meta') {
        if (!rule.name?.trim()) {
            errors.push(`Choose the ${key === 'meta' ? 'metadata key' : key === 'field' ? 'item field' : 'attribute'} to filter on.`);
            return null;
        }
        rule.name = rule.name.trim();
    }
    if (rule.op === 'exists') {
        return { ...rule, value: rule.value === false ? false : true };
    }
    if (rule.op === 'between') {
        const pair = Array.isArray(rule.value) ? rule.value : [];
        if (pair.length !== 2 || pair.some((item) => item === '' || item === null || item === undefined)) {
            errors.push(`A ${key} rule needs a start and an end.`);
            return null;
        }
        return { ...rule, value: pair };
    }
    const numeric = ['confidence', 'agreement', 'comments', 'size'].includes(key);
    if (numeric) {
        if (typeof rule.value !== 'number' || !Number.isFinite(rule.value)) {
            errors.push(`A ${key} rule needs a number.`);
            return null;
        }
        return rule;
    }
    if (typeof rule.value !== 'string') {
        if (rule.value === null || rule.value === undefined || rule.value === '') {
            errors.push(`A ${key} rule needs a value.`);
            return null;
        }
        return rule;
    }
    const value = rule.value.trim();
    if (!value) {
        errors.push(`A ${key} rule needs a value.`);
        return null;
    }
    rule.value = value;
    return rule;
}

function pruneTree(tree: FilterGroup): FilterGroup | null {
    const errors: string[] = [];
    const cleaned = pruneNode(tree, errors);
    if (errors.length) throw new Error(errors[0]);
    if (cleaned === null) return null;
    return isGroup(cleaned) ? cleaned : { op: 'and', rules: [cleaned] };
}

function countRules(node: Row | null): number {
    if (!node) return 0;
    if (isGroup(node)) return node.rules.reduce((sum, child) => sum + countRules(child), 0);
    return 1;
}

const OP_SYMBOL: Record<string, string> = {
    eq: '=', ne: '≠', in: 'in', not_in: 'not in', gte: '≥', gt: '>', lte: '≤', lt: '<',
    between: 'between', contains: 'contains', has: 'has', exists: 'exists',
};

function describeRule(rule: FilterRule): string {
    const key = rule.key;
    const label = RULE_FIELDS.find(([value]) => value === key)?.[1] ?? key;
    if (key === 'updated') {
        const pair = Array.isArray(rule.value) ? rule.value : [];
        return `Updated ${String(pair[0] ?? '')} – ${String(pair[1] ?? '')}`;
    }
    if (key === 'similarity') {
        const target = rule.image ? rule.image : `“${rule.text ?? ''}”`;
        return `Similar to ${target}`;
    }
    if (key === 'size') return `${label} ${rule.dimension ?? 'area'} ${OP_SYMBOL[rule.op ?? 'eq']} ${String(rule.value)}`;
    if (key === 'agreement') {
        const target = rule.target === 'agreement_ai' ? ' incl. AI' : '';
        return `Agreement${target} ${OP_SYMBOL[rule.op ?? 'eq']} ${String(rule.value)}`;
    }
    if (key === 'attribute' || key === 'field' || key === 'meta') {
        const name = rule.name ?? '';
        if (rule.op === 'exists') return `${label} ${name} ${rule.value === false ? 'missing' : 'set'}`;
        return `${label} ${name} ${OP_SYMBOL[rule.op ?? 'eq']} ${String(rule.value)}`;
    }
    if (rule.op === 'exists') return `${label} ${rule.value === false ? 'none' : 'set'}`;
    return `${label} ${OP_SYMBOL[rule.op ?? 'eq']} ${String(rule.value ?? '')}`;
}

function describe(node: Row): string {
    if (isGroup(node)) {
        const parts = node.rules.map(describe);
        const joiner = node.op === 'or' ? ' or ' : node.op === 'not' ? ' not ' : ' and ';
        return node.op === 'not' ? `not (${parts[0] ?? ''})` : parts.join(joiner);
    }
    return describeRule(node);
}

export function createFilterBuilder(options: {
    onChange: (tree: FilterGroup | null) => void;
}): FilterBuilder {
    const root = requireId('filter-builder');
    const button = requireId<HTMLButtonElement>('filter-btn');
    const panel = requireId('filter-panel');
    const chipsHost = requireId('rule-chips');
    const badge = requireId('filter-count');
    let schema = indexSchema(null);
    let committed: FilterGroup | null = null;
    let draft: FilterGroup = { op: 'and', rules: [] };
    let errorText = '';
    const close = initPopover(root);

    button.addEventListener('click', () => {
        if (!panel.hidden) {
            draft = committed ? structuredClone(committed) : { op: 'and', rules: [] };
            errorText = '';
            renderPanel();
        }
    });

    function renderPanel(): void {
        const body = h('div', { class: 'vb-fb__body' });
        body.append(renderGroup(draft, 0, null));
        const error = errorText ? h('p', { class: 'vb-fb__error', role: 'alert' }, errorText) : null;
        const actions = h('div', { class: 'vb-fb__actions' },
            h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', onclick: () => {
                    draft = { op: 'and', rules: [] };
                    errorText = '';
                    renderPanel();
                },
            }, 'Clear'),
            h('button', { type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', onclick: () => close() }, 'Cancel'),
            h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm vf-btn--primary', onclick: () => {
                    try {
                        const next = pruneTree(draft);
                        committed = next;
                        close();
                        renderCommitted();
                        options.onChange(next);
                    } catch (error) {
                        errorText = error instanceof Error ? error.message : String(error);
                        renderPanel();
                    }
                },
            }, 'Apply filters'));
        const children: Array<Node> = [
            h('h3', { class: 'vb-fb__title' }, 'Filter images'),
            h('p', { class: 'vf-hint' }, 'Combine rules with AND or OR; groups nest. Applying also saves the view.'),
            body,
        ];
        if (error) children.push(error);
        children.push(actions);
        panel.replaceChildren(...children);
        initSelects(panel);
        panel.querySelectorAll<HTMLInputElement>('input[data-stepper]').forEach(enhanceStepper);
    }

    function renderGroup(group: FilterGroup, depth: number, removeGroup: (() => void) | null): HTMLElement {
        const opButtons = group.op === 'not'
            ? null
            : h('span', { class: 'vb-fb__op', role: 'group', 'aria-label': 'Match' },
                h('button', {
                    type: 'button', class: group.op === 'and' ? 'is-active' : '', 'aria-pressed': String(group.op === 'and'),
                    onclick: () => { group.op = 'and'; renderPanel(); },
                }, 'AND'),
                h('button', {
                    type: 'button', class: group.op === 'or' ? 'is-active' : '', 'aria-pressed': String(group.op === 'or'),
                    onclick: () => { group.op = 'or'; renderPanel(); },
                }, 'OR'));
        const children = group.rules.map((child, index) => isGroup(child)
            ? renderGroup(child, depth + 1, () => { group.rules.splice(index, 1); renderPanel(); })
            : renderRule(child, () => { group.rules.splice(index, 1); renderPanel(); }));
        return h('div', { class: `vb-fb__group${depth > 0 ? ' vb-fb__group--nested' : ''}` },
            h('div', { class: 'vb-fb__group-head' },
                depth === 0 ? h('span', { class: 'vb-fb__match' }, 'Match') : null,
                opButtons,
                h('span', { class: 'vb-fb__spacer' }),
                depth < 2 ? h('button', {
                    type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', onclick: () => {
                        group.rules.push({ op: 'or', rules: [] });
                        renderPanel();
                    },
                }, '+ Group') : null,
                removeGroup ? h('button', {
                    type: 'button', class: 'vb-fb__remove', 'aria-label': 'Remove group', onclick: removeGroup,
                }, '×') : null),
            h('div', { class: 'vb-fb__rules' },
                ...(children.length ? children : [h('p', { class: 'vf-hint vb-fb__empty' }, 'No rules yet.')]),
                h('button', {
                    type: 'button', class: 'vf-btn vf-btn--sm vb-fb__add', onclick: () => {
                        const rule = defaultRule('class', schema);
                        group.rules.push(rule);
                        renderPanel();
                    },
                }, h('i', { class: 'fas fa-plus', 'aria-hidden': 'true' }), 'Rule')));
    }

    function renderRule(rule: FilterRule, remove: () => void): HTMLElement {
        const keyOptions = RULE_FIELDS.map(([value, label]): [string, string] => [value, label]);
        const keySelect = selectOf(keyOptions, rule.key, 'Filter by', (value) => {
            const fresh = defaultRule(value, schema);
            Object.keys(rule).forEach((prop) => delete (rule as unknown as Record<string, unknown>)[prop]);
            Object.assign(rule, fresh);
            renderPanel();
        });
        const opList = OPS[rule.key] ?? [['eq', '=']];
        const opSelect = selectOf(opList, rule.op ?? 'eq', 'Operator', (value) => {
            rule.op = value as FilterRule['op'];
            if (value === 'exists') rule.value = true;
            if (value === 'between' && !Array.isArray(rule.value)) {
                const current = Number(rule.value);
                rule.value = Number.isFinite(current) ? [current, current] : [0, 0];
            }
            if (value !== 'exists' && value !== 'between' && typeof rule.value === 'object') {
                const pair = Array.isArray(rule.value) ? rule.value : [];
                rule.value = pair[0] ?? '';
            }
            renderPanel();
        });
        const value = valueControl(rule);
        return h('div', { class: 'vb-fb__rule', 'data-key': rule.key },
            keySelect,
            rule.key === 'similarity' ? null : opSelect,
            value,
            h('button', { type: 'button', class: 'vb-fb__remove', 'aria-label': 'Remove rule', onclick: remove }, '×'));
    }

    function valueControl(rule: FilterRule): HTMLElement {
        const key = rule.key;
        const label = 'Value';
        if (key === 'updated') {
            const pair = Array.isArray(rule.value) ? rule.value : [];
            const parse = (raw: unknown): Date | undefined => {
                if (typeof raw !== 'string') return undefined;
                const [year, month, day] = raw.slice(0, 10).split('-').map(Number);
                return year && month && day ? new Date(year, month - 1, day) : undefined;
            };
            const today = new Date();
            const fallback: DateSpan = { from: new Date(today.getFullYear(), today.getMonth(), today.getDate() - 6), to: today };
            const span: DateSpan = {
                from: parse(pair[0]) ?? fallback.from,
                to: parse(pair[1]) ?? fallback.to,
            };
            rule.value = [dayIso(span.from), dayIso(span.to)];
            return dateRange({
                label: 'Updated between',
                value: span,
                latest: new Date(2200, 0, 1),
                onChange: (next) => {
                    rule.value = [dayIso(next.from), dayIso(next.to)];
                },
            });
        }
        if (key === 'similarity') {
            const imageMode = rule.image !== undefined;
            const modeSelect = selectOf(SIM_MODES, imageMode ? 'image' : 'text', 'Similarity query', (value) => {
                if (value === 'image') {
                    delete rule.text;
                    rule.image = rule.image ?? '';
                } else {
                    delete rule.image;
                    rule.text = rule.text ?? '';
                }
                renderPanel();
            });
            const input = imageMode
                ? textInput(rule.image ?? '', 'example.jpg', 'Example image filename', (v) => { rule.image = v; })
                : textInput(rule.text ?? '', 'e.g. forklift at night', 'Text description', (v) => { rule.text = v; });
            const score = numberInput(rule.min_score ?? 0.3, 'Minimum similarity', (v) => { rule.min_score = v; });
            return h('span', { class: 'vb-fb__value' }, modeSelect, input,
                h('label', { class: 'vb-fb__score' }, 'min', score));
        }
        if (key === 'class' && schema.classes.length) {
            const options: Array<[string, string]> = schema.classes.map((name) => [name, name]);
            return selectOf(options, String(rule.value ?? ''), label, (v) => { rule.value = v; });
        }
        if (key === 'status') return selectOf(STATUSES, String(rule.value ?? 'done'), label, (v) => { rule.value = v; });
        if (key === 'stage') return selectOf(STAGES, String(rule.value ?? 'new'), label, (v) => { rule.value = v; });
        if (key === 'size') {
            const dimension = selectOf(DIMENSIONS, rule.dimension ?? 'area', 'Dimension', (v) => {
                rule.dimension = v as FilterRule['dimension'];
            });
            return h('span', { class: 'vb-fb__value' }, dimension, numericControl(rule, 'Size'));
        }
        if (key === 'agreement' && rule.op !== 'exists') {
            const target = selectOf(
                [['agreement', 'Agreement'], ['agreement_ai', 'Agreement incl. AI']],
                rule.target ?? 'agreement', 'Agreement target', (v) => {
                    rule.target = v as FilterRule['target'];
                });
            return h('span', { class: 'vb-fb__value' }, target, numericControl(rule, 'Agreement (0..1)'));
        }
        if (['confidence', 'agreement', 'comments'].includes(key)) {
            if (rule.op === 'exists') {
                return selectOf([['1', 'any'], ['0', 'none']], rule.value === false ? '0' : '1', 'Has any', (v) => {
                    rule.value = v === '1';
                });
            }
            return numericControl(rule, label);
        }
        if (key === 'attribute' || key === 'field' || key === 'meta') {
            const nameOptions = key === 'attribute'
                ? schema.attributes
                : key === 'field' ? schema.fields : [];
            const nameControl = nameOptions.length
                ? selectOf(nameOptions, rule.name ?? nameOptions[0][0], key === 'meta' ? 'Metadata key' : key === 'field' ? 'Item field' : 'Attribute', (v) => {
                    rule.name = v;
                    if (key === 'field') {
                        const type = schema.fieldTypes.get(v);
                        rule.op = type === 'multi' ? 'has' : 'eq';
                        rule.value = '';
                        renderPanel();
                    }
                })
                : textInput(rule.name ?? '', key === 'meta' ? 'device' : key, key === 'attribute' ? 'Attribute key' : 'Key', (v) => { rule.name = v; });
            const exists = rule.op === 'exists';
            const valuePart = exists
                ? selectOf([['1', 'set'], ['0', 'missing']], rule.value === false ? '0' : '1', 'Exists', (v) => { rule.value = v === '1'; })
                : textInput(String(rule.value ?? ''), 'Value', 'Value', (v) => { rule.value = v; });
            return h('span', { class: 'vb-fb__value' }, nameControl, valuePart);
        }
        if (rule.op === 'exists') {
            return selectOf([['1', 'set'], ['0', 'missing']], rule.value === false ? '0' : '1', 'Exists', (v) => {
                rule.value = v === '1';
            });
        }
        const placeholder = key === 'annotator' || key === 'reviewer' ? 'username'
            : key === 'origin' ? 'model:* or agent:*'
            : key === 'split' ? 'train, val, test…'
            : key === 'tag' ? 'tag value'
            : key === 'class' ? 'class name' : 'Value';
        return textInput(String(rule.value ?? ''), placeholder, label, (v) => { rule.value = v; });
    }

    function numericControl(rule: FilterRule, label: string): HTMLElement {
        if (rule.op === 'between') {
            const pair = Array.isArray(rule.value) ? rule.value : [0, 0];
            const low = numberInput(pair[0] as number, `${label} minimum`, (v) => { rule.value = [v, (rule.value as number[])[1] ?? 0]; });
            const high = numberInput(pair[1] as number, `${label} maximum`, (v) => { rule.value = [(rule.value as number[])[0] ?? 0, v]; });
            return h('span', { class: 'vb-fb__range' }, low, h('span', { class: 'vb-fb__sep' }, '–'), high);
        }
        const value = Array.isArray(rule.value) ? rule.value[0] : rule.value;
        return numberInput(typeof value === 'number' ? value : 0, label, (v) => { rule.value = v; });
    }

    function renderCommitted(): void {
        const count = countRules(committed);
        badge.textContent = String(count);
        badge.hidden = count === 0;
        button.classList.toggle('is-active', count > 0);
        if (!committed || !committed.rules.length) {
            chipsHost.replaceChildren();
            chipsHost.hidden = true;
            return;
        }
        const chips = committed.rules.map((child, index) => h('span', { class: 'vb-filter-chip vb-rule-chip' },
            h('span', {}, describe(child)),
            h('button', {
                type: 'button', 'aria-label': `Remove filter ${describe(child)}`,
                onclick: () => {
                    committed?.rules.splice(index, 1);
                    if (committed && !committed.rules.length) committed = null;
                    renderCommitted();
                    options.onChange(committed);
                },
            }, '×')));
        chipsHost.replaceChildren(...chips);
        chipsHost.hidden = false;
    }

    function setTree(tree: FilterGroup | null): void {
        committed = tree && Array.isArray(tree.rules) && tree.rules.length ? tree : null;
        draft = committed ? structuredClone(committed) : { op: 'and', rules: [] };
        renderCommitted();
    }

    renderCommitted();
    return {
        setSchema(next) {
            schema = indexSchema(next);
            if (!panel.hidden) renderPanel();
        },
        setTree,
        getTree: () => committed,
        refresh: renderCommitted,
    };
}

export { countRules };
