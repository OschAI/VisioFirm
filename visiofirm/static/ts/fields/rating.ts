/** A rating field: a row of numbered choices from min to max (1–5 by default). */
import { h } from '../dom.js';
import { widgetBox, type FieldWidget, type FieldWidgetFactory } from './field.js';

export const ratingWidget: FieldWidgetFactory = (defn, raw, options): FieldWidget => {
    const low = Math.floor(defn.min ?? 1);
    const high = Math.floor(defn.max ?? 5);
    let chosen: number | undefined = typeof raw === 'number' && Number.isFinite(raw) ? Math.round(raw) : undefined;
    const buttons: HTMLButtonElement[] = [];
    const show = (value: number | undefined): void => {
        for (const button of buttons) {
            const on = value !== undefined && Number(button.dataset.value) === value;
            button.classList.toggle('is-active', on);
            button.setAttribute('aria-pressed', String(on));
        }
    };
    const pick = (value: number | undefined): void => {
        chosen = value;
        show(value);
        error.hidden = true;
        options.onChange(value);
    };
    for (let value = low; value <= high; value++) {
        const button = h('button', {
            type: 'button',
            class: 'vf-rating__btn',
            id: value === low ? options.id : undefined,
            'data-value': String(value),
            'aria-label': `${options.label}: ${value}`,
            'aria-pressed': String(chosen === value),
            disabled: Boolean(options.disabled),
        }, String(value));
        if (chosen === value) button.classList.add('is-active');
        button.addEventListener('click', () => {
            if (defn.required && chosen === value) return;
            pick(chosen === value ? undefined : value);
        });
        buttons.push(button);
    }
    const clear = defn.required ? null : h('button', {
        type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', disabled: Boolean(options.disabled),
        'aria-label': `Clear ${options.label}`,
        onclick: () => pick(undefined),
    }, 'Clear');
    const host = h('div', { class: 'vf-rating', role: 'group', 'aria-label': options.label },
        ...buttons, clear);
    const { box, error } = widgetBox(host);
    return {
        element: box,
        getValue: () => chosen,
        setError(message) {
            error.textContent = message ?? '';
            error.hidden = !message;
        },
        focus: () => buttons[0]?.focus(),
    };
};
