/**
 * Typed DOM lookups.
 *
 * `document.getElementById` returns `HTMLElement`, so every `.value`,
 * `.checked` or `.dataset` access needs a cast. Doing that inline hundreds of
 * times is noise; naming the element type at the lookup is both shorter and
 * documents what the markup is expected to contain.
 */

import { ApiError } from './errorReporter.js';
import { keepInside } from './place.js';

/** Look up by id, or `null` when absent. */
export function byId<T extends HTMLElement = HTMLElement>(id: string): T | null {
    return document.getElementById(id) as T | null;
}

/** Look up by id, failing loudly when the markup does not contain it. */
export function requireId<T extends HTMLElement = HTMLElement>(id: string): T {
    const element = document.getElementById(id);
    if (!element) throw new Error(`Expected an element with id "${id}"`);
    return element as T;
}

/** What an event happened on, or null when that is no part of the page (the window, say). */
export function targetOf(event: Event): Node | null {
    return event.target instanceof Node ? event.target : null;
}

export function query<T extends Element = HTMLElement>(
    selector: string,
    root: ParentNode = document,
): T | null {
    return root.querySelector<T>(selector);
}

/** Look up by selector, failing loudly when the markup does not contain it. */
export function requireQuery<T extends Element = HTMLElement>(selector: string, root: ParentNode = document): T {
    const element = root.querySelector<T>(selector);
    if (!element) throw new Error(`Expected an element matching "${selector}"`);
    return element;
}

export function queryAll<T extends Element = HTMLElement>(
    selector: string,
    root: ParentNode = document,
): T[] {
    return Array.from(root.querySelectorAll<T>(selector));
}

/** Read and parse the JSON configuration the server embeds in the page. */
export function readConfig<T>(id = 'app-config'): T {
    return JSON.parse(requireId(id).textContent ?? '{}') as T;
}

/** Show a choice's button as picked or not, to the eye and to a screen reader. */
export function setPicked(button: Element, picked: boolean, className = 'is-active'): void {
    button.classList.toggle(className, picked);
    button.setAttribute('aria-pressed', String(picked));
}

/** Whether a dialog is open: it owns every key while it is. */
export function dialogIsOpen(): boolean {
    return document.querySelector('dialog:modal, .modal.is-open') !== null;
}

/**
 * Whether an event target is somewhere the user is typing.
 *
 * Keyboard shortcuts must not fire while a field has focus, and the check was
 * written out three times, each reaching for `isContentEditable` on a bare
 * `EventTarget` that does not have it.
 */
export function isTypingTarget(target: EventTarget | null): boolean {
    if (dialogIsOpen()) return true;
    if (!(target instanceof HTMLElement)) return false;
    // The keys of a tour's bubble are its own buttons'.
    if (target.closest('.driver-popover')) return true;
    return target.tagName === 'INPUT'
        || target.tagName === 'TEXTAREA'
        || target.tagName === 'SELECT'
        || target.isContentEditable;
}

/** In a menu the arrow keys, Home and End move, and Tab leaves it. */
export function menuKeys(panel: HTMLElement, leave: () => void): void {
    panel.addEventListener('keydown', (event) => {
        const all = queryAll<HTMLElement>('[role^="menuitem"]', panel);
        const at = all.findIndex((item) => item === document.activeElement);
        const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: -1 }[event.key];
        if (to !== undefined) {
            event.preventDefault();
            all.at(to % all.length)?.focus();
        } else if (event.key === 'Tab') {
            leave();
        }
    });
}

/**
 * A button that opens a panel below it. The panel closes on a click outside
 * it or on Escape; a drag that starts inside and ends outside (a slider) does
 * not count as outside. In a menu the arrow keys, Home and End move and Tab
 * leaves it. Returns what closes it, for an action in the panel.
 */
export function initPopover(
    root: HTMLElement,
    toggle = requireQuery<HTMLButtonElement>(':scope > button', root),
    panel = requireQuery(':scope > .vf-popover__panel', root),
): () => void {
    const menu = panel.getAttribute('role') === 'menu';
    const items = () => queryAll<HTMLElement>('[role^="menuitem"]', panel);
    const setOpen = (open: boolean) => {
        panel.hidden = !open;
        toggle.setAttribute('aria-expanded', String(open));
        if (open) keepInside(panel);
    };
    window.addEventListener('resize', () => { if (!panel.hidden) keepInside(panel); });
    toggle.addEventListener('click', (event) => {
        setOpen(panel.hidden);
        // A click from the keyboard has no position: the menu takes the focus.
        if (menu && !panel.hidden && event.detail === 0) items()[0]?.focus();
    });
    if (menu) {
        menuKeys(panel, () => {
            setOpen(false);
            toggle.focus();
        });
    }
    document.addEventListener('pointerdown', (event) => {
        const target = targetOf(event);
        if (!panel.hidden && !toggle.contains(target) && !panel.contains(target)) setOpen(false);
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
export function errorText(error: unknown): string {
    if (error instanceof ApiError && error.incident) return `${error.message} (incident ${error.incident})`;
    return error instanceof Error ? error.message : String(error);
}

/** Replace ``target``'s content with one coloured message. */
export function flash(target: HTMLElement, text: string, kind: 'ok' | 'error' | 'note' = 'note'): void {
    target.replaceChildren(h('div', { class: `vf-flash vf-flash-${kind}` }, text));
}

/** Say in `target` what failed, with a button that tries it again. */
export function flashRetry(target: HTMLElement, what: string, error: unknown, run: () => void): void {
    const again = h('button', { type: 'button', class: 'vf-btn vf-btn--sm', onclick: () => {
        target.replaceChildren();
        run();
    } }, 'Try again');
    target.replaceChildren(h('div', { class: 'vf-flash vf-flash-error' }, `${what}: ${errorText(error)} `, again));
}

/** Build an element: `h('div', {class: 'x'}, 'text', child)`. */
export function h<K extends keyof HTMLElementTagNameMap>(
    tag: K,
    attrs: Record<string, string | boolean | ((e: Event) => void)> = {},
    ...children: Array<Node | string | null | undefined | false>
): HTMLElementTagNameMap[K] {
    const element = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
        if (typeof value === 'function') element.addEventListener(key.replace(/^on/, ''), value);
        else if (value === true) element.setAttribute(key, '');
        else if (value !== false) element.setAttribute(key, value);
    }
    for (const child of children) {
        if (child === null || child === undefined || child === false) continue;
        element.append(typeof child === 'string' ? document.createTextNode(child) : child);
    }
    return element;
}

/** "512 B", "3.4 MB", "120 GB": binary units, one decimal under a hundred. */
export function formatBytes(value: number): string {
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
export function plural(count: number, noun: string): string {
    return `${count.toLocaleString()} ${noun}${count === 1 ? '' : 's'}`;
}

/**
 * No browser context menu anywhere over an editor's canvas area: the image,
 * depth and 3D views, and what floats over them. Text fields keep theirs, for
 * copy and paste.
 */
export function blockContextMenu(area: Element | null): void {
    area?.addEventListener('contextmenu', (event) => {
        const target = event.target;
        if (target instanceof Element && target.closest('input, textarea, select, [contenteditable="true"]')) return;
        event.preventDefault();
    });
}
