/** Date and date-time fields: text inputs checked against the schema's format. */
import { h } from '../../core/dom.js';
import { widgetBox, type FieldWidget, type FieldWidgetFactory } from './field.js';

const DATE = /^\d{4}-\d{2}-\d{2}$/;

function dateWidget(kind: 'date' | 'datetime'): FieldWidgetFactory {
    return (defn, raw, options): FieldWidget => {
        const input = h('input', {
            type: 'text',
            class: 'vf-input',
            id: options.id,
            'aria-label': options.label,
            'aria-required': defn.required ? 'true' : 'false',
            disabled: Boolean(options.disabled),
            autocomplete: 'off',
            spellcheck: 'false',
            placeholder: kind === 'date' ? 'YYYY-MM-DD' : 'YYYY-MM-DD HH:MM',
        });
        input.value = typeof raw === 'string' ? raw : '';
        const { box, error } = widgetBox(input);
        input.addEventListener('change', () => {
            const text = input.value.trim();
            if (text === '') {
                error.hidden = true;
                options.onChange(undefined);
                return;
            }
            if (kind === 'date' && !DATE.test(text)) {
                error.textContent = 'Use YYYY-MM-DD';
                error.hidden = false;
                return;
            }
            if (kind === 'datetime' && !DATE.test(text.slice(0, 10))) {
                error.textContent = 'Use YYYY-MM-DD HH:MM';
                error.hidden = false;
                return;
            }
            error.hidden = true;
            options.onChange(text);
        });
        return {
            element: box,
            getValue: () => (input.value.trim() === '' ? undefined : input.value.trim()),
            setError(message) {
                error.textContent = message ?? '';
                error.hidden = !message;
            },
            focus: () => input.focus(),
        };
    };
}

export const dateFieldWidget: FieldWidgetFactory = dateWidget('date');
export const datetimeFieldWidget: FieldWidgetFactory = dateWidget('datetime');
