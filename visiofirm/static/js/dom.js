/**
 * Typed DOM lookups.
 *
 * `document.getElementById` returns `HTMLElement`, so every `.value`,
 * `.checked` or `.dataset` access needs a cast. Doing that inline hundreds of
 * times is noise; naming the element type at the lookup is both shorter and
 * documents what the markup is expected to contain.
 */
import { ApiError } from './errorReporter.js';
import { keepInside } from './ui/place.js';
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
/** Show a choice's button as picked or not, to the eye and to a screen reader. */
export function setPicked(button, picked, className = 'is-active') {
    button.classList.toggle(className, picked);
    button.setAttribute('aria-pressed', String(picked));
}
/** Whether a dialog is open: it owns every key while it is. */
export function dialogIsOpen() {
    return document.querySelector('dialog:modal, .modal.is-open') !== null;
}
/**
 * Whether an event target is somewhere the user is typing.
 *
 * Keyboard shortcuts must not fire while a field has focus, and the check was
 * written out three times, each reaching for `isContentEditable` on a bare
 * `EventTarget` that does not have it.
 */
export function isTypingTarget(target) {
    if (dialogIsOpen())
        return true;
    if (!(target instanceof HTMLElement))
        return false;
    return target.tagName === 'INPUT'
        || target.tagName === 'TEXTAREA'
        || target.tagName === 'SELECT'
        || target.isContentEditable;
}
/**
 * A button that opens a panel below it. The panel closes on a click outside
 * it or on Escape; a drag that starts inside and ends outside (a slider) does
 * not count as outside. In a menu the arrow keys, Home and End move and Tab
 * leaves it. Returns what closes it, for an action in the panel.
 */
export function initPopover(root, toggle = query(':scope > button', root), panel = query(':scope > .vf-popover__panel', root)) {
    const menu = panel.getAttribute('role') === 'menu';
    const items = () => queryAll('[role^="menuitem"]', panel);
    const setOpen = (open) => {
        panel.hidden = !open;
        toggle.setAttribute('aria-expanded', String(open));
        if (open)
            keepInside(panel);
    };
    toggle.addEventListener('click', (event) => {
        setOpen(panel.hidden);
        // A click from the keyboard has no position: the menu takes the focus.
        if (menu && !panel.hidden && event.detail === 0)
            items()[0]?.focus();
    });
    if (menu) {
        panel.addEventListener('keydown', (event) => {
            const all = items();
            const at = all.indexOf(document.activeElement);
            const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: -1 }[event.key];
            if (to !== undefined) {
                event.preventDefault();
                all.at(to % all.length)?.focus();
            }
            else if (event.key === 'Tab') {
                setOpen(false);
                toggle.focus();
            }
        });
    }
    document.addEventListener('pointerdown', (event) => {
        const target = event.target;
        if (!panel.hidden && !toggle.contains(target) && !panel.contains(target))
            setOpen(false);
    });
    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && !panel.hidden) {
            setOpen(false);
            toggle.focus();
        }
    });
    return () => setOpen(false);
}
/** What to show for a failed request: the server's own message, and the incident to quote when there is one. */
export function errorText(error) {
    if (error instanceof ApiError && error.incident)
        return `${error.message} (incident ${error.incident})`;
    return error instanceof Error ? error.message : String(error);
}
/** Replace ``target``'s content with one coloured message. */
export function flash(target, text, kind = 'note') {
    target.replaceChildren(h('div', { class: `vf-flash vf-flash-${kind}` }, text));
}
/** Build an element: `h('div', {class: 'x'}, 'text', child)`. */
export function h(tag, attrs = {}, ...children) {
    const element = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
        if (typeof value === 'function')
            element.addEventListener(key.replace(/^on/, ''), value);
        else if (value === true)
            element.setAttribute(key, '');
        else if (value !== false)
            element.setAttribute(key, value);
    }
    for (const child of children) {
        if (child === null || child === undefined || child === false)
            continue;
        element.append(typeof child === 'string' ? document.createTextNode(child) : child);
    }
    return element;
}
/** "512 B", "3.4 MB", "120 GB": binary units, one decimal under a hundred. */
export function formatBytes(value) {
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let size = value;
    let unit = 0;
    while (size >= 1024 && unit < units.length - 1) {
        size /= 1024;
        unit += 1;
    }
    return `${size.toFixed(unit === 0 || size >= 100 ? 0 : 1)} ${units[unit]}`;
}
/** "1 file", "1,200 files". */
export function plural(count, noun) {
    return `${count.toLocaleString()} ${noun}${count === 1 ? '' : 's'}`;
}
/**
 * No browser context menu anywhere over an editor's canvas area: the image,
 * depth and 3D views, and what floats over them. Text fields keep theirs, for
 * copy and paste.
 */
export function blockContextMenu(area) {
    area?.addEventListener('contextmenu', (event) => {
        const target = event.target;
        if (target instanceof Element && target.closest('input, textarea, select, [contenteditable="true"]'))
            return;
        event.preventDefault();
    });
}
//# sourceMappingURL=dom.js.map