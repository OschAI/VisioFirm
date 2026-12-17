/** The shared field engine's browser half: types, widgets and the attribute form. */
export { FIELD_WIDGETS, createFieldWidget, renderAttributeForm } from './form.js';
export { attributeLabel, isMissingAttribute, widgetBox, } from './field.js';
import { isMissingAttribute } from './field.js';
export { choicesOf, hotkeyOf, nextValue, withChoice } from './keys.js';
/** Whether a `show_if` condition is met by a field's values. */
export function showIfMatches(defn, values) {
    const rule = defn.show_if;
    if (!rule)
        return true;
    const value = values?.[rule.field];
    if (rule.in !== undefined && rule.in !== null)
        return Array.isArray(rule.in) && rule.in.includes(value);
    return value === rule.equals;
}
/** The required attributes a set of values leaves empty, in schema order. */
export function missingRequiredAttributes(schema, values) {
    return schema.filter((defn) => {
        if (!defn.required || !showIfMatches(defn, values))
            return false;
        const value = values?.[defn.key] !== undefined ? values?.[defn.key] : defn.default;
        return isMissingAttribute(defn, value);
    });
}
//# sourceMappingURL=index.js.map