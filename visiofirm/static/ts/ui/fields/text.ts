/** A free-text field: an input, or a transcription box when it holds a sentence. */
import { h } from '../../core/dom.js';
import { widgetBox, type FieldWidget, type FieldWidgetFactory } from './field.js';

export const textWidget: FieldWidgetFactory = (defn, raw, options): FieldWidget => {
    const input = h('input', {
        type: 'text',
        class: 'vf-input',
        id: options.id,
        'aria-label': options.label,
        'aria-required': defn.required ? 'true' : 'false',
        disabled: Boolean(options.disabled),
        autocomplete: 'off',
        spellcheck: 'false',
    });
    input.value = typeof raw === 'string' ? raw : '';
    const { box, error } = widgetBox(input);
    input.addEventListener('change', () => {
        error.hidden = true;
        options.onChange(input.value === '' ? undefined : input.value);
    });
    return {
        element: box,
        getValue: () => (input.value === '' ? undefined : input.value),
        setError(message) {
            error.textContent = message ?? '';
            error.hidden = !message;
        },
        focus: () => input.focus(),
    };
};
