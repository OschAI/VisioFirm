/** The shared field engine's browser half: types, widgets and the attribute form. */
export { FIELD_WIDGETS, createFieldWidget, renderAttributeForm } from './form.js';
export type { AttributeForm, AttributeFormOptions } from './form.js';
export {
    attributeLabel, isMissingAttribute, showIfMatches, widgetBox,
} from './field.js';
export type { FieldWidget, FieldWidgetFactory, WidgetOptions } from './field.js';

import type { AttributeDef } from '../../core/types.js';
import { isMissingAttribute, showIfMatches } from './field.js';

export { choicesOf, hotkeyOf, nextValue, withChoice } from './keys.js';
export type { Choice } from './keys.js';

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
