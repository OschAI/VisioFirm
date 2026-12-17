/** A select field: one choice from the attribute's options, in a W4 select. */
import { h } from '../dom.js';
import { enhanceSelect } from '../ui/select.js';
import { widgetBox } from './field.js';
export const selectWidget = (defn, raw, options) => {
    const select = h('select', { class: 'vf-select',
        id: options.id,
        'aria-label': options.label,
        'aria-required': defn.required ? 'true' : 'false',
        disabled: Boolean(options.disabled),
    });
    if (!defn.required)
        select.append(h('option', { value: '' }, '—'));
    for (const option of defn.options ?? [])
        select.append(h('option', { value: option }, option));
    select.value = typeof raw === 'string' ? raw : '';
    const host = h('div', { class: 'vf-field__host' });
    host.append(select);
    enhanceSelect(select);
    const { box, error } = widgetBox(host);
    select.addEventListener('change', () => {
        error.hidden = true;
        options.onChange(select.value === '' ? undefined : select.value);
    });
    return {
        element: box,
        getValue: () => (select.value === '' ? undefined : select.value),
        setError(message) {
            error.textContent = message ?? '';
            error.hidden = !message;
        },
        focus() {
            host.querySelector('.vf-sel__btn')?.focus();
        },
    };
};
//# sourceMappingURL=select.js.map