/**
 * The page's own dialogs: a `.modal` in the template, opened and closed here.
 *
 * Not a native `<dialog>` because the tray must stay in reach above it: a
 * failed import is told there. While one is open the rest of the page but the
 * tray is inert, so Tab stays inside; Esc, its close button and the backdrop
 * close it, and the focus goes back to what opened it.
 */
import { queryAll } from '../core/dom.js';

export interface Modal {
    open(): void;
    close(): void;
    isOpen(): boolean;
}

const FIELD = 'input:not([type="hidden"]):not(:disabled), textarea, button:not(.close-btn):not(:disabled)';

export function initModal(modal: HTMLElement, onClose?: () => void): Modal {
    let opener: Element | null = null;
    let blocked: HTMLElement[] = [];
    const isOpen = () => modal.classList.contains('is-open');

    function open(): void {
        if (isOpen()) return;
        opener = document.activeElement;
        for (let node: HTMLElement = modal; node.parentElement && node !== document.body; node = node.parentElement) {
            for (const other of node.parentElement.children) {
                if (other === node || !(other instanceof HTMLElement) || other.inert || other.matches('.vf-tray, script, style, link')) continue;
                other.inert = true;
                blocked.push(other);
            }
        }
        modal.classList.add('is-open');
        const first = queryAll<HTMLElement>(FIELD, modal).find((field) => field.checkVisibility());
        (first ?? modal.querySelector<HTMLElement>('.close-btn'))?.focus();
    }

    function close(): void {
        if (!isOpen()) return;
        modal.classList.remove('is-open');
        blocked.forEach((other) => { other.inert = false; });
        blocked = [];
        if (opener instanceof HTMLElement) opener.focus();
        onClose?.();
    }

    queryAll('.close-btn, [data-close]', modal).forEach((button) => button.addEventListener('click', close));
    modal.addEventListener('mousedown', (event) => { if (event.target === modal) close(); });
    document.addEventListener('keydown', (event) => {
        // A list or a confirm open over it takes the key first.
        if (event.key !== 'Escape' || event.defaultPrevented || !isOpen() || document.querySelector('dialog:modal')) return;
        event.preventDefault();
        close();
    });
    return { open, close, isOpen };
}
