/** The fields of a filter rule, and the small controls that bulk actions share with them. */
import { dayIso, parseDay, timeZone } from '../../core/days.js';
import { h } from '../../core/dom.js';
import type { FilterRule } from '../../core/types.js';
import { dateRange } from '../../ui/dateRange.js';
import { LIKE_IMAGE, LIKE_TEXT, pairOf, type Option, type SchemaIndex } from './filterRules.js';

const STATUSES: readonly Option[] = [['done', 'Annotated'], ['pre_annotated', 'With suggestions'], ['unannotated', 'Not annotated']];
const STAGES: readonly Option[] = [
    ['new', 'New'], ['in_progress', 'In progress'], ['submitted', 'Submitted'],
    ['in_review', 'In review'], ['rework', 'Rework'], ['done', 'Done'],
];
const DIMENSIONS: readonly Option<NonNullable<FilterRule['dimension']>>[] = [
    ['width', 'Width'], ['height', 'Height'], ['area', 'Area (pixels)'],
    ['min_side', 'Shorter side'], ['max_side', 'Longer side'],
];
const TARGETS: readonly Option<NonNullable<FilterRule['target']>>[] = [['agreement', 'Agreement'], ['agreement_ai', 'Agreement incl. AI']];
const PLACEHOLDERS: Record<string, string> = {
    annotator: 'username', reviewer: 'username', origin: 'model:* or agent:*', split: 'train, val, test…', tag: 'tag value',
    class: 'class name',
};

export function selectOf<T extends string>(options: readonly Option<T>[], value: string, label: string,
                                           onChange: (value: T) => void): HTMLSelectElement {
    const select = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': label },
        ...options.map(([one, text]) => new Option(text, one, false, one === value)));
    select.addEventListener('change', () => {
        const chosen = options.find(([one]) => one === select.value);
        if (chosen) onChange(chosen[0]);
    });
    return select;
}

export function textInput(value: string, placeholder: string, label: string, onInput: (value: string) => void): HTMLInputElement {
    const input = h('input', { type: 'text', class: 'vf-input', placeholder, 'aria-label': label, value });
    input.addEventListener('input', () => onInput(input.value));
    return input;
}

export function numberInput(value: number, label: string, onInput: (value: number) => void): HTMLInputElement {
    const input = h('input', {
        type: 'text', class: 'vf-input', 'data-stepper': 'sm', inputmode: 'decimal', 'aria-label': label, value: String(value),
    });
    input.addEventListener('input', () => {
        const number = Number(input.value);
        if (input.value.trim() !== '' && Number.isFinite(number)) onInput(number);
    });
    return input;
}

const together = (...parts: HTMLElement[]): HTMLElement => h('span', { class: 'vb-fb__value' }, ...parts);
const numberOf = (value: unknown): number => (typeof value === 'number' ? value : 0);

function numericControl(rule: FilterRule, label: string): HTMLElement {
    const pair = pairOf(rule, 0).map(numberOf);
    if (rule.op !== 'between') {
        return numberInput(Array.isArray(rule.value) ? pair[0] : numberOf(rule.value), label, (value) => { rule.value = value; });
    }
    const end = (at: 0 | 1, name: string) => numberInput(pair[at], `${label} ${name}`, (value) => {
        pair[at] = value;
        rule.value = [...pair];
    });
    return h('span', { class: 'vb-fb__range' }, end(0, 'minimum'), h('span', { class: 'vb-fb__sep' }, '–'), end(1, 'maximum'));
}

function daysControl(rule: FilterRule): HTMLElement {
    const [from, to] = pairOf(rule, null);
    const today = new Date();
    const span = {
        from: parseDay(from) ?? new Date(today.getFullYear(), today.getMonth(), today.getDate() - 6),
        to: parseDay(to) ?? today,
    };
    rule.value = [dayIso(span.from), dayIso(span.to)];
    return dateRange({
        label: 'Updated between', value: span, latest: new Date(2200, 0, 1),
        onChange: (next) => {
            rule.value = [dayIso(next.from), dayIso(next.to)];
            rule.tz = timeZone;
        },
    });
}

function similarityControl(rule: FilterRule, redraw: () => void): HTMLElement {
    const byImage = rule.image !== undefined;
    const mode = selectOf([['image', 'Example image'], ['text', 'Text description']], byImage ? 'image' : 'text', 'Similarity query', (value) => {
        for (const part of ['image', 'text', 'min_score', 'limit'] as const) delete rule[part];
        Object.assign(rule, value === 'image' ? LIKE_IMAGE : LIKE_TEXT);
        redraw();
    });
    const input = byImage
        ? textInput(rule.image ?? '', 'example.jpg', 'Example image filename', (value) => { rule.image = value; })
        : textInput(rule.text ?? '', 'e.g. forklift at night', 'Text description', (value) => { rule.text = value; });
    const reach = (word: string, field: HTMLElement): HTMLElement => h('label', { class: 'vb-fb__score' }, word, field);
    return together(mode, input,
        ...(rule.min_score === undefined ? []
            : [reach('min', numberInput(rule.min_score, 'Minimum similarity', (value) => { rule.min_score = value; }))]),
        ...(rule.limit === undefined ? []
            : [reach('best', numberInput(rule.limit, 'Number of images', (value) => { rule.limit = value; }))]));
}

const existsControl = (rule: FilterRule, label: string, [yes, no]: readonly [string, string]): HTMLElement =>
    selectOf([['1', yes], ['0', no]], rule.value === false ? '0' : '1', label, (value) => { rule.value = value === '1'; });

/** An attribute, an item field or a metadata key: which, and its value. */
function namedControl(rule: FilterRule, schema: SchemaIndex, redraw: () => void): HTMLElement {
    const known = rule.key === 'attribute' ? schema.attributes : rule.key === 'field' ? schema.fields : [];
    const name = known.length
        ? selectOf(known, rule.name ?? known[0][0], rule.key === 'field' ? 'Item field' : 'Attribute', (value) => {
            rule.name = value;
            if (rule.key !== 'field') return;
            rule.op = schema.fieldTypes.get(value) === 'multi' ? 'has' : 'eq';
            rule.value = '';
            redraw();
        })
        : textInput(rule.name ?? '', rule.key === 'meta' ? 'device' : rule.key, rule.key === 'attribute' ? 'Attribute key' : 'Key',
            (value) => { rule.name = value; });
    return together(name, rule.op === 'exists' ? existsControl(rule, 'Exists', ['set', 'missing'])
        : textInput(String(rule.value ?? ''), 'Value', 'Value', (value) => { rule.value = value; }));
}

/** The controls for a rule's value, which write into the rule; `redraw` when others are needed. */
export function valueControl(rule: FilterRule, schema: SchemaIndex, redraw: () => void): HTMLElement {
    const oneOf = (options: readonly Option[], fallback: string) =>
        selectOf(options, String(rule.value ?? fallback), 'Value', (value) => { rule.value = value; });
    switch (rule.key) {
        case 'updated': return daysControl(rule);
        case 'similarity': return similarityControl(rule, redraw);
        case 'status': return oneOf(STATUSES, 'done');
        case 'stage': return oneOf(STAGES, 'new');
        case 'attribute': case 'field': case 'meta': return namedControl(rule, schema, redraw);
        case 'size':
            return together(selectOf(DIMENSIONS, rule.dimension ?? 'area', 'Dimension', (value) => { rule.dimension = value; }),
                numericControl(rule, 'Size'));
        case 'confidence': case 'agreement': case 'comments':
            if (rule.op === 'exists') return existsControl(rule, 'Has any', ['any', 'none']);
            if (rule.key !== 'agreement') return numericControl(rule, 'Value');
            return together(selectOf(TARGETS, rule.target ?? 'agreement', 'Agreement target', (value) => { rule.target = value; }),
                numericControl(rule, 'Agreement (0..1)'));
    }
    if (rule.key === 'class' && schema.classes.length) return oneOf(schema.classes.map((name) => [name, name] as const), '');
    if (rule.op === 'exists') return existsControl(rule, 'Exists', ['set', 'missing']);
    return textInput(String(rule.value ?? ''), PLACEHOLDERS[rule.key] ?? 'Value', 'Value', (value) => { rule.value = value; });
}
