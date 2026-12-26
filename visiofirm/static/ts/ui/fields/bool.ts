/** A checkbox field: true or false, in a W4 check. */
import { h } from '../../core/dom.js';
import { widgetBox, type FieldWidget, type FieldWidgetFactory } from './field.js';

export const boolWidget: FieldWidgetFactory = (defn, raw, options): FieldWidget => {
    const input = h('input', {
        type: 'checkbox',
        class: 'vf-check',
        id: options.id,
        'aria-label': options.label,
        'aria-required': defn.required ? 'true' : 'false',
        disabled: Boolean(options.disabled),
    });
    input.checked = raw === true;
    const { box, error } = widgetBox(input);
    input.addEventListener('change', () => {
        error.hidden = true;
        options.onChange(input.checked);
    });
    return {
        element: box,
        getValue: () => input.checked,
        setError(message) {
            error.textContent = message ?? '';
            error.hidden = !message;
        },
        focus: () => input.focus(),
    };
};
