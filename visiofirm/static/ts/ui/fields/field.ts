/** The contract every field widget implements, and the shared value checks. */
import { h } from '../../core/dom.js';
import type { AttributeDef } from '../../core/types.js';

export interface FieldWidget {
    /** What to put in the form row. */
    readonly element: HTMLElement;
    /** The value to store, or undefined when cleared. */
    getValue(): unknown;
    setError(message: string | null): void;
    focus(): void;
}

export interface WidgetOptions {
    id: string;
    label: string;
    disabled?: boolean;
    onChange: (value: unknown) => void;
}

export type FieldWidgetFactory = (
    defn: AttributeDef,
    value: unknown,
    options: WidgetOptions,
) => FieldWidget;

/** Whether a field's `show_if` is met by the values beside it. */
export function showIfMatches(defn: AttributeDef, values: Record<string, unknown> | undefined): boolean {
    const rule = defn.show_if;
    if (!rule) return true;
    const value = values?.[rule.field];
    return rule.in ? rule.in.some((one) => one === value) : value === rule.equals;
}

/** A control with its error line underneath. */
export function widgetBox(control: HTMLElement): { box: HTMLElement; error: HTMLElement } {
    const error = h('span', { class: 'vf-field__error', role: 'alert', hidden: true });
    return { box: h('div', { class: 'vf-field__control' }, control, error), error };
}

/** Whether a value leaves a field unfilled; mirrors ``fields.is_missing`` on the server. */
export function isMissingAttribute(defn: AttributeDef, value: unknown): boolean {
    if (defn.type === 'bool' || defn.type === 'boolean') return value !== true;
    if (value === undefined || value === null) return true;
    if (defn.type === 'select' || defn.type === 'choice' || defn.type === 'text'
        || defn.type === 'date' || defn.type === 'datetime') {
        return typeof value !== 'string' || value.trim() === '';
    }
    if (defn.type === 'multi') return !Array.isArray(value) || value.length === 0;
    if (defn.type === 'number' || defn.type === 'count' || defn.type === 'rating') {
        return typeof value !== 'number' || !Number.isFinite(value);
    }
    return false;
}

/** "occluded" -> "Occluded", "person_role" -> "Person role". */
export function attributeLabel(key: string): string {
    const spaced = key.replace(/[_-]+/g, ' ').trim();
    return spaced ? spaced[0].toUpperCase() + spaced.slice(1) : key;
}
