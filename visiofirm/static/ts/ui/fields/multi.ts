/** A multi-choice field: several options, shown as chips by the W4 multi-select. */
import { h } from '../../core/dom.js';
import { enhanceSelect } from '../select.js';
import { widgetBox, type FieldWidget, type FieldWidgetFactory } from './field.js';

export const multiWidget: FieldWidgetFactory = (defn, raw, options): FieldWidget => {
    const selected = new Set(Array.isArray(raw) ? raw.map(String) : []);
    const select = h('select', { class: 'vf-select',
        id: options.id,
        multiple: true,
        'aria-label': options.label,
        'aria-required': defn.required ? 'true' : 'false',
        disabled: Boolean(options.disabled),
    });
    for (const option of defn.options ?? []) {
        const element = h('option', { value: option }, option);
        element.selected = selected.has(option);
        select.append(element);
    }
    const host = h('div', { class: 'vf-field__host' });
    host.append(select);
    enhanceSelect(select);
    const { box, error } = widgetBox(host);
    const read = (): string[] => Array.from(select.selectedOptions).map((option) => option.value);
    select.addEventListener('change', () => {
        error.hidden = true;
        const values = read();
        options.onChange(values.length ? values : undefined);
    });
    return {
        element: box,
        getValue: () => {
            const values = read();
            return values.length ? values : undefined;
        },
        setError(message) {
            error.textContent = message ?? '';
            error.hidden = !message;
        },
        focus() {
            host.querySelector<HTMLInputElement>('.vf-chipsel input')?.focus();
        },
    };
};
