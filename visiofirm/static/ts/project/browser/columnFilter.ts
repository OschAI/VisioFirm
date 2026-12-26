/** The filter of one custom column: the popover under its header, with a control for the column's format. */
import { dayIso, parseDay } from '../../core/days.js';
import { h, setPicked, targetOf } from '../../core/dom.js';
import { placeNear } from '../../core/place.js';
import type { AttributeDef, FilterOp } from '../../core/types.js';
import { dateRange, type DateSpan } from '../../ui/dateRange.js';
import { isNumericFormat } from '../../ui/fields/schema.js';
import { enhanceSelect } from '../../ui/select.js';
import { enhanceStepper } from '../../ui/stepper.js';
import type { GridColumn } from './columns.js';
import { filterColumn, filters, type ColumnFilter } from './filters.js';

/** What the popover asks, and the conditions that come of it. */
interface Question {
    elements: HTMLElement[];
    read(): ColumnFilter[];
}

type Current = readonly ColumnFilter[];

/** What a person typed: with commas, a list of values. */
function typedValues(text: string): string | string[] {
    if (!text.includes(',')) return text;
    return text.split(',').map((part) => part.trim()).filter((part) => part !== '');
}

/** The value as its field in the menu has it. */
const shownValue = (entry: ColumnFilter | undefined): string => [entry?.value ?? ''].flat().join(', ');
const withOp = (current: Current, op: FilterOp): string => shownValue(current.find((entry) => entry.op === op));

function askDays(label: string, current: Current, withTime: boolean): Question {
    const from = parseDay(withOp(current, 'gte'));
    const to = parseDay(withOp(current, 'lte'));
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const weekAgo = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 6);
    // Matches the picker's own default (Last 7 days) when no filter exists yet.
    let span: DateSpan = from && to ? { from, to } : { from: weekAgo, to: today };
    return {
        elements: [h('p', { class: 'vf-hint' }, 'Pick the first and last day to keep.'),
            dateRange({ label, value: span, latest: new Date(2200, 0, 1), onChange: (next) => { span = next; } })],
        read: () => [
            { op: 'gte', value: `${dayIso(span.from)}${withTime ? 'T00:00:00' : ''}` },
            { op: 'lte', value: `${dayIso(span.to)}${withTime ? 'T23:59:59.999999' : ''}` },
        ],
    };
}

/** One of the values that a field can have; `has` for a field that holds several. */
function askValues(label: string, current: Current, options: ReadonlyArray<readonly [value: string, text: string]>, several: boolean): Question {
    const selected = new Set(current.flatMap((entry) => entry.value));
    const chips = options.map(([value, text]) => {
        const button = h('button', { type: 'button', class: 'vf-chip vb-filter__chip', 'data-value': text }, text);
        setPicked(button, selected.has(value));
        button.addEventListener('click', () => {
            if (selected.has(value)) selected.delete(value);
            else selected.add(value);
            setPicked(button, selected.has(value));
        });
        return button;
    });
    return {
        elements: [h('div', { class: 'vb-filter__chips', role: 'group', 'aria-label': `${label} values` }, ...chips)],
        read: () => {
            if (several) return [...selected].map((value) => ({ op: 'has', value }));
            return selected.size ? [{ op: 'in', value: [...selected] }] : [];
        },
    };
}

/** A choice whose values are not known. */
function askTyped(label: string, current: Current): Question {
    const input = h('input', {
        type: 'text', class: 'vf-input', placeholder: 'Choose…', 'aria-label': `${label} value`, value: shownValue(current[0]),
    });
    return {
        elements: [h('label', { class: 'vb-filter__label' }, 'Value', input)],
        read: () => (input.value.trim() ? [{ op: 'in', value: typedValues(input.value.trim()) }] : []),
    };
}

function askRange(label: string, current: Current): Question {
    const field = (name: string, op: FilterOp) => h('input', {
        type: 'text', class: 'vf-input', 'data-stepper': 'sm', inputmode: 'decimal',
        'aria-label': `${label} ${name}`, placeholder: 'Any', value: withOp(current, op),
    });
    const min = field('minimum', 'gte');
    const max = field('maximum', 'lte');
    const elements = [h('p', { class: 'vf-hint' }, 'A range of values.'),
        h('div', { class: 'vb-filter__range' },
            h('label', { class: 'vb-filter__label' }, 'Min', min),
            h('label', { class: 'vb-filter__label' }, 'Max', max))];
    enhanceStepper(min);
    enhanceStepper(max);
    const bound = (op: FilterOp, text: string): ColumnFilter[] =>
        (text !== '' && Number.isFinite(Number(text)) ? [{ op, value: String(Number(text)) }] : []);
    return { elements, read: () => [...bound('gte', min.value.trim()), ...bound('lte', max.value.trim())] };
}

const TEXT_OPS: ReadonlyArray<readonly [FilterOp, string]> = [['contains', 'Contains'], ['eq', 'Equals'], ['ne', 'Is not']];

function askText(label: string, current: Current): Question {
    const input = h('input', {
        type: 'text', class: 'vf-input', 'aria-label': `${label} contains`, placeholder: 'Contains…', value: shownValue(current[0]),
    });
    const select = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': 'Filter type' },
        ...TEXT_OPS.map(([value, text]) => h('option', { value }, text)));
    select.value = current[0]?.op ?? 'contains';
    const elements = [h('label', { class: 'vb-filter__label' }, 'Filter', select), h('label', { class: 'vb-filter__label' }, 'Value', input)];
    enhanceSelect(select);
    return {
        elements,
        read: () => {
            const text = input.value.trim();
            const op = TEXT_OPS.find(([value]) => value === select.value)?.[0] ?? 'contains';
            return text ? [{ op, value: op === 'eq' ? typedValues(text) : text }] : [];
        },
    };
}

const CHOICES = ['choice', 'select', 'multi', 'bool', 'boolean'];

function questionFor({ label, format, defn }: GridColumn, field: AttributeDef | undefined, current: Current): Question {
    if (format === 'date' || format === 'datetime') return askDays(label, current, format === 'datetime');
    if (format === 'boolean' || field?.type === 'bool' || field?.type === 'boolean') {
        return askValues(label, current, [['1', 'true'], ['0', 'false']], false);
    }
    if (format === 'choice' || (field && CHOICES.includes(field.type))) {
        if (!field?.options?.length) return askTyped(label, current);
        return askValues(label, current, field.options.map((option) => [option, option] as const), field.type === 'multi');
    }
    return defn && isNumericFormat(format ?? 'text') ? askRange(label, current) : askText(label, current);
}

let closeOpen: (() => void) | null = null;

/** Ask for a column's filter under `anchor`, its button; `field` is the item field it shows, if it shows one. */
export function openColumnFilter(column: GridColumn, field: AttributeDef | undefined, anchor: HTMLElement): void {
    closeOpen?.();
    const question = questionFor(column, field, filters.columns.get(column.key) ?? []);
    const close = (): void => {
        document.removeEventListener('pointerdown', outside);
        document.removeEventListener('keydown', escape);
        anchor.setAttribute('aria-expanded', 'false');
        if (pop.matches(':popover-open')) pop.hidePopover();
        pop.remove();
        closeOpen = null;
    };
    const set = (conditions: ColumnFilter[]): void => {
        close();
        filterColumn(column.key, conditions);
    };
    const button = (text: string, look: string, onclick: () => void) =>
        h('button', { type: 'button', class: `vf-btn vf-btn--sm vf-btn--${look}`, onclick }, text);
    const pop = h('div', { class: 'vf-float vb-filter-pop', role: 'dialog', 'aria-label': `Filter ${column.label}` },
        h('h2', { class: 'vb-filter__title' }, column.label),
        h('div', { class: 'vb-filter__body' }, ...question.elements),
        h('div', { class: 'vb-filter__actions' },
            button('Clear', 'ghost', () => set([])),
            button('Cancel', 'ghost', close),
            button('Apply', 'primary', () => set(question.read()))));
    const outside = (event: PointerEvent): void => {
        const target = targetOf(event);
        if (!pop.contains(target) && !anchor.contains(target)) close();
    };
    const escape = (event: KeyboardEvent): void => { if (event.key === 'Escape') close(); };
    pop.popover = 'manual';
    document.body.append(pop);
    pop.showPopover();
    placeNear(pop, anchor, 'bottom', 6, 'start');
    anchor.setAttribute('aria-expanded', 'true');
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', escape);
    closeOpen = close;
}
