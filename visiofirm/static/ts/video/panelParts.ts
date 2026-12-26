/** What the parts of the side panel for an object are made of. */
import { h } from '../core/dom.js';

export function sectionTitle(text: string, meta?: string): HTMLElement {
    return h('div', { class: 'vv-object__section-head' },
        h('h2', { class: 'vv-object__heading' }, text),
        meta ? h('span', { class: 'vv-object__meta' }, meta) : null);
}
