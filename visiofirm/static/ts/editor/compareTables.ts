/** The Compare tab's two tables of agreement: by task and by field. */
import { h } from '../core/dom.js';
import type { Comparison } from '../core/types.js';

export const percent = (value: number | null): string => (value === null ? '–' : `${Math.round(value * 100)}%`);

/** The weighted mean of the per-task agreements, or null when no task has one. */
export function weightedTaskAgreement(tasks: NonNullable<Comparison['tasks']>): number | null {
    const scored = tasks.filter((task) => task.agreement !== null && task.weight > 0);
    if (!scored.length) return null;
    const total = scored.reduce((sum, task) => sum + task.weight, 0);
    if (total <= 0) return null;
    return scored.reduce((sum, task) => sum + task.weight * (task.agreement ?? 0), 0) / total;
}

/** How far the passes agree on each task; null when the image was compared on none. */
export function taskTable(tasks: NonNullable<Comparison['tasks']>): HTMLElement | null {
    if (!tasks.length) return null;
    return h('section', { class: 'ma-compare__extra', 'aria-label': 'Agreement by task' },
        h('h2', { class: 'ma-compare__subhead' }, 'By task'),
        h('div', { class: 'ma-compare__scroll' }, h('table', { class: 'ma-compare__sub ma-cmp-tasks' },
            h('thead', {}, h('tr', {},
                h('th', {}, 'Task'), h('th', {}, 'Metric'), h('th', {}, 'Weight'), h('th', {}, 'Agreement'))),
            h('tbody', {}, ...tasks.map((task) => {
                return h('tr', { 'data-task': task.task },
                    h('td', {}, task.task),
                    h('td', {}, task.metric ?? '–'),
                    h('td', {}, task.weight.toFixed(1)),
                    h('td', {}, h('span', { class: `ma-agree ma-agree--${task.agreement === null ? 'none' : task.agreement >= 0.8 ? 'good' : 'warn'}` },
                        percent(task.agreement))));
            })))));
}

/** A field's value, as a cell shows it. */
const showValue = (value: unknown): string => {
    if (value === undefined || value === null || value === '') return '–';
    if (Array.isArray(value)) return value.length ? value.join(', ') : '–';
    if (typeof value === 'boolean') return value ? 'yes' : 'no';
    if (typeof value === 'object') return JSON.stringify(value);
    return String(value);
};

/** What each pass answered in each item field; null when there are none. */
export function fieldTable(comparison: Comparison): HTMLElement | null {
    const fields = comparison.fields ?? [];
    if (!fields.length) return null;
    const namesAll = new Map<string, string>([
        ...comparison.participants.map((p) => [p.key, p.name] as const),
        ['final', 'Final'], ['ai', 'AI'],
    ]);
    const fieldKeys: string[] = [];
    for (const field of fields) {
        for (const key of Object.keys(field.values)) {
            if (!fieldKeys.includes(key)) fieldKeys.push(key);
        }
    }
    const orderedFieldKeys = [
        ...(fieldKeys.includes('final') ? ['final'] : []),
        ...comparison.participants.map((p) => p.key).filter((key) => fieldKeys.includes(key)),
        ...fieldKeys.filter((key) => key !== 'final' && !comparison.participants.some((p) => p.key === key)),
    ];
    return h('section', { class: 'ma-compare__extra', 'aria-label': 'Agreement by field' },
        h('h2', { class: 'ma-compare__subhead' }, 'By field'),
        h('div', { class: 'ma-compare__scroll' }, h('table', { class: 'ma-compare__sub ma-cmp-fields' },
            h('thead', {}, h('tr', {},
                h('th', {}, 'Field'), h('th', {}, 'Type'), h('th', {}, 'Weight'),
                ...orderedFieldKeys.map((key) => h('th', {}, namesAll.get(key) ?? key)),
                h('th', {}, 'Agreement'), h('th', {}, 'Most say'))),
            h('tbody', {}, ...fields.map((field) => {
                const shown = orderedFieldKeys.map((key) => showValue(field.values[key]));
                const distinct = new Set(shown);
                return h('tr', { 'data-field': field.field },
                    h('td', {}, field.field),
                    h('td', {}, field.type),
                    h('td', {}, field.weight.toFixed(1)),
                    ...orderedFieldKeys.map((key, at) => h('td', { class: distinct.size > 1 ? 'is-different' : '' },
                        shown[at])),
                    h('td', {}, percent(field.agreement)),
                    h('td', {}, showValue(field.merged)));
            })))));
}
