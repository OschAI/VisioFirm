/**
 * Typed DOM lookups.
 *
 * `document.getElementById` returns `HTMLElement`, so every `.value`,
 * `.checked` or `.dataset` access needs a cast. Doing that inline hundreds of
 * times is noise; naming the element type at the lookup is both shorter and
 * documents what the markup is expected to contain.
 */
/** Look up by id, or `null` when absent. */
export function byId(id) {
    return document.getElementById(id);
}
/** Look up by id, failing loudly when the markup does not contain it. */
export function requireId(id) {
    const element = document.getElementById(id);
    if (!element)
        throw new Error(`Expected an element with id "${id}"`);
    return element;
}
export function query(selector, root = document) {
    return root.querySelector(selector);
}
export function queryAll(selector, root = document) {
    return Array.from(root.querySelectorAll(selector));
}
/** Read and parse the JSON configuration the server embeds in the page. */
export function readConfig(id = 'app-config') {
    return JSON.parse(requireId(id).textContent ?? '{}');
}
/**
 * Whether an event target is somewhere the user is typing.
 *
 * Keyboard shortcuts must not fire while a field has focus, and the check was
 * written out three times, each reaching for `isContentEditable` on a bare
 * `EventTarget` that does not have it.
 */
export function isTypingTarget(target) {
    if (!(target instanceof HTMLElement))
        return false;
    return target.tagName === 'INPUT'
        || target.tagName === 'TEXTAREA'
        || target.isContentEditable;
}
//# sourceMappingURL=dom.js.map