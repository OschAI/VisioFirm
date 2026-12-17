/** The shared field engine's browser half: types, widgets and the attribute form. */
export { FIELD_WIDGETS, createFieldWidget, renderAttributeForm } from './form.js';
export type { AttributeForm, AttributeFormOptions } from './form.js';
export {
    attributeLabel, isMissingAttribute, widgetBox,
} from './field.js';
export type { FieldWidget, FieldWidgetFactory, WidgetOptions } from './field.js';

import type { AttributeDef } from '../types.js';
import { isMissingAttribute } from './field.js';

export { choicesOf, hotkeyOf, nextValue, withChoice } from './keys.js';
export type { Choice } from './keys.js';

/** Whether a `show_if` condition is met by a field's values. */
export function showIfMatches(defn: AttributeDef, values: Record<string, unknown> | undefined): boolean {
    const rule = defn.show_if;
    if (!rule) return true;
    const value = values?.[rule.field];
    if (rule.in !== undefined && rule.in !== null) return Array.isArray(rule.in) && rule.in.includes(value as never);
    return value === rule.equals;
}

/** The required attributes a set of values leaves empty, in schema order. */
export function missingRequiredAttributes(
    schema: readonly AttributeDef[],
    values: Record<string, unknown> | undefined,
): AttributeDef[] {
    return schema.filter((defn) => {
        if (!defn.required || !showIfMatches(defn, values)) return false;
        const value = values?.[defn.key] !== undefined ? values?.[defn.key] : defn.default;
        return isMissingAttribute(defn, value);
    });
}
