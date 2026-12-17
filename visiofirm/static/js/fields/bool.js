/** A checkbox field: true or false, in a W4 check. */
import { h } from '../dom.js';
import { widgetBox } from './field.js';
export const boolWidget = (defn, raw, options) => {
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
//# sourceMappingURL=bool.js.map