/** A number field: a W4 stepper, with an empty value meaning "not set". */
import { h } from '../../core/dom.js';
import { enhanceStepper } from '../stepper.js';
import { widgetBox, type FieldWidget, type FieldWidgetFactory } from './field.js';

export const numberWidget: FieldWidgetFactory = (defn, raw, options): FieldWidget => {
    const input = h('input', {
        type: 'text',
        class: 'vf-input',
        id: options.id,
        'data-stepper': 'sm',
        'aria-label': options.label,
        'aria-required': defn.required ? 'true' : 'false',
        disabled: Boolean(options.disabled),
        step: 'any',
    });
    input.value = typeof raw === 'number' && Number.isFinite(raw) ? String(raw) : '';
    if (defn.min !== undefined && defn.min !== null) input.min = String(defn.min);
    if (defn.max !== undefined && defn.max !== null) input.max = String(defn.max);
    const host = h('div', { class: 'vf-field__host' });
    host.append(input);
    enhanceStepper(input);
    const { box, error } = widgetBox(host);
    const getValue = (): number | undefined => {
        const text = input.value.trim();
        if (text === '') return undefined;
        const value = Number(text);
        return Number.isFinite(value) ? value : undefined;
    };
    input.addEventListener('change', () => {
        const text = input.value.trim();
        const value = text === '' ? undefined : Number(text);
        if (text !== '' && !Number.isFinite(value)) {
            error.textContent = 'Enter a number';
            error.hidden = false;
            return;
        }
        error.hidden = true;
        options.onChange(value);
    });
    return {
        element: box,
        getValue,
        setError(message) {
            error.textContent = message ?? '';
            error.hidden = !message;
        },
        focus: () => input.focus(),
    };
};

/** A whole-number field: a counter entered with the stepper. */
export const countWidget: FieldWidgetFactory = (defn, raw, options) => {
    const widget = numberWidget(defn, raw, options);
    const input = widget.element.querySelector<HTMLInputElement>('input');
    if (input) {
        input.step = '1';
        input.inputMode = 'numeric';
        if (!input.hasAttribute('min') && defn.type === 'count') input.min = '0';
    }
    return widget;
};
