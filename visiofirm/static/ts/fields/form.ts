/** The attribute form: one widget per field type, shared by the editor and settings. */
import { h } from '../dom.js';
import type { AttributeDef } from '../types.js';
import { boolWidget } from './bool.js';
import { dateFieldWidget, datetimeFieldWidget } from './date.js';
import { hotkeyOf } from './keys.js';
import { attributeLabel, type FieldWidget, type FieldWidgetFactory } from './field.js';
import { multiWidget } from './multi.js';
import { countWidget, numberWidget } from './number.js';
import { ratingWidget } from './rating.js';
import { selectWidget } from './select.js';
import { textWidget } from './text.js';
import { keyCaps } from '../ui/keyCaps.js';

/** One factory per field type; new field types plug in here. */
export const FIELD_WIDGETS: Record<string, FieldWidgetFactory> = {
    select: selectWidget,
    choice: selectWidget,
    multi: multiWidget,
    bool: boolWidget,
    boolean: boolWidget,
    number: numberWidget,
    count: countWidget,
    rating: ratingWidget,
    text: textWidget,
    date: dateFieldWidget,
    datetime: datetimeFieldWidget,
};

export function createFieldWidget(
    defn: AttributeDef,
    value: unknown,
    options: { id: string; label: string; disabled?: boolean; onChange: (value: unknown) => void },
): FieldWidget {
    const factory = FIELD_WIDGETS[defn.type] ?? textWidget;
    return factory(defn, value, options);
}

export interface AttributeFormOptions {
    disabled?: boolean;
    idPrefix?: string;
    /** Called with the new value; undefined clears the attribute. */
    onChange: (key: string, value: unknown) => void;
}

export interface AttributeForm {
    element: HTMLElement;
    widget(key: string): FieldWidget | undefined;
    setError(key: string, message: string | null): void;
    focus(key: string): void;
}

/** Render a class's attributes as rows of labels and widgets. */
export function renderAttributeForm(
    schema: readonly AttributeDef[],
    values: Record<string, unknown>,
    options: AttributeFormOptions,
): AttributeForm {
    const widgets = new Map<string, FieldWidget>();
    const rows: HTMLElement[] = [];
    const byKey = new Map(schema.map((defn) => [defn.key, defn]));
    const current = new Map<string, unknown>();
    for (const defn of schema) current.set(defn.key, values[defn.key] !== undefined ? values[defn.key] : defn.default);
    const visible = (defn: AttributeDef): boolean => {
        const rule = defn.show_if;
        if (!rule) return true;
        const value = current.get(rule.field);
        if (rule.in !== undefined && rule.in !== null) return Array.isArray(rule.in) && rule.in.includes(value as never);
        return value === rule.equals;
    };
    const refreshVisibility = (): void => {
        for (const row of rows) {
            const defn = byKey.get(row.dataset.attr ?? '');
            if (defn) row.hidden = !visible(defn);
        }
    };
    const prefix = options.idPrefix ?? 'attr';
    for (const defn of schema) {
        const id = `${prefix}-${defn.key}`;
        const label = attributeLabel(defn.key);
        const widget = createFieldWidget(defn, current.get(defn.key), {
            id,
            label,
            disabled: options.disabled,
            onChange: (value) => {
                current.set(defn.key, value);
                refreshVisibility();
                options.onChange(defn.key, value);
            },
        });
        widgets.set(defn.key, widget);
        const row = h('div', { class: 'ma-attr', 'data-attr': defn.key, hidden: !visible(defn) },
            h('label', { class: 'ma-attr__label', for: id },
                h('span', { class: 'ma-attr__name' }, label),
                defn.required ? h('span', { class: 'ma-attr__req', 'aria-hidden': 'true' }, ' *') : null,
                defn.hotkey ? keyCaps(hotkeyOf(defn) ?? '', { className: 'ma-attr__key', hidden: true }) : null),
            h('div', { class: 'ma-attr__control' }, widget.element));
        rows.push(row);
    }
    return {
        element: h('div', { class: 'ma-attrs' }, ...rows),
        widget: (key) => widgets.get(key),
        setError(key, message) {
            widgets.get(key)?.setError(message);
            const row = rows.find((candidate) => candidate.dataset.attr === key);
            row?.classList.toggle('is-missing', Boolean(message));
        },
        focus(key) {
            const row = rows.find((candidate) => candidate.dataset.attr === key);
            if (row && !row.hidden) widgets.get(key)?.focus();
        },
    };
}
