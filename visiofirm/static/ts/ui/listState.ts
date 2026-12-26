/** What a list or a menu says while it has nothing to show: that it loads, that it is empty, or that it failed. */
import { h } from '../core/dom.js';
import { refreshSelect } from './select.js';

/** One line in a menu, in place of its choices; its value is empty. */
export function menuSays(select: HTMLSelectElement | null, text: string): void {
    if (!select) return;
    select.replaceChildren(new Option(text, ''));
    refreshSelect(select);
}

export const loadingLine = (what: string): HTMLElement =>
    h('p', { class: 'vf-list-state', role: 'status' }, h('span', { class: 'vf-spin', 'aria-hidden': 'true' }), ` Loading ${what}…`);

/** That a list could not be loaded, with a way to ask for it again. */
export const failedLine = (what: string, retry: () => void): HTMLElement =>
    h('p', { class: 'vf-list-state' }, `Could not load ${what}. `, h('button', { type: 'button', class: 'ma-link', onclick: retry }, 'Retry'));
