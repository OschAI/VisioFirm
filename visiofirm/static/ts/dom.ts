/**
 * Typed DOM lookups.
 *
 * `document.getElementById` returns `HTMLElement`, so every `.value`,
 * `.checked` or `.dataset` access needs a cast. Doing that inline hundreds of
 * times is noise; naming the element type at the lookup is both shorter and
 * documents what the markup is expected to contain.
 */

import { ApiError } from './errorReporter.js';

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

export function query<T extends Element = HTMLElement>(
    selector: string,
    root: ParentNode = document,
): T | null {
    return root.querySelector<T>(selector);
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

/**
 * Whether an event target is somewhere the user is typing.
 *
 * Keyboard shortcuts must not fire while a field has focus, and the check was
 * written out three times, each reaching for `isContentEditable` on a bare
 * `EventTarget` that does not have it.
 */
export function isTypingTarget(target: EventTarget | null): boolean {
    // A modal dialog (a confirm, say) owns every key while it is open.
    if (document.querySelector('dialog:modal')) return true;
    if (!(target instanceof HTMLElement)) return false;
    return target.tagName === 'INPUT'
        || target.tagName === 'TEXTAREA'
        || target.tagName === 'SELECT'
        || target.isContentEditable;
}

/**
 * A button that opens a panel below it. The panel closes on a click outside
 * it or on Escape; a drag that starts inside and ends outside (a slider) does
 * not count as outside. Returns what closes it, for an action in the panel.
 */
export function initPopover(root: HTMLElement): () => void {
    const toggle = query<HTMLButtonElement>(':scope > button', root);
    const panel = query(':scope > .vf-popover__panel', root);
    const setOpen = (open: boolean) => {
        panel.hidden = !open;
        toggle.setAttribute('aria-expanded', String(open));
    };
    toggle.addEventListener('click', () => setOpen(panel.hidden));
    document.addEventListener('pointerdown', (event) => {
        if (!panel.hidden && !root.contains(event.target as Node)) setOpen(false);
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
