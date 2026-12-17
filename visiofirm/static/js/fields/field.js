/** The contract every field widget implements, and the shared value checks. */
import { h } from '../dom.js';
/** A control with its error line underneath. */
export function widgetBox(control) {
    const error = h('span', { class: 'vf-field__error', role: 'alert', hidden: true });
    return { box: h('div', { class: 'vf-field__control' }, control, error), error };
}
/** Whether a value leaves a field unfilled; mirrors ``fields.is_missing`` on the server. */
export function isMissingAttribute(defn, value) {
    if (defn.type === 'bool' || defn.type === 'boolean')
        return value !== true;
    if (value === undefined || value === null)
        return true;
    if (defn.type === 'select' || defn.type === 'choice' || defn.type === 'text'
        || defn.type === 'date' || defn.type === 'datetime') {
        return typeof value !== 'string' || value.trim() === '';
    }
    if (defn.type === 'multi')
        return !Array.isArray(value) || value.length === 0;
    if (defn.type === 'number' || defn.type === 'count' || defn.type === 'rating') {
        return typeof value !== 'number' || !Number.isFinite(value);
    }
    return false;
}
/** "occluded" -> "Occluded", "person_role" -> "Person role". */
export function attributeLabel(key) {
    const spaced = key.replace(/[_-]+/g, ' ').trim();
    return spaced ? spaced[0].toUpperCase() + spaced.slice(1) : key;
}
//# sourceMappingURL=field.js.map