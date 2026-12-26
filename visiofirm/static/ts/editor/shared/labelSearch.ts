/** The class search box of both editors, over their `.class-tag` buttons. */
import { h } from '../../core/dom.js';

/** Under the search box while no class is found. */
const none = h('p', { class: 'vf-list-state', role: 'status', hidden: true }, 'No class matches.');

/** Show only the classes whose name contains the search text, or say that there is none. */
export function filterLabels(input: HTMLInputElement, tags: HTMLElement[]): void {
    const search = input.value.trim().toLowerCase();
    for (const tag of tags) tag.hidden = !(tag.dataset.class ?? '').toLowerCase().includes(search);
    if (!none.isConnected) input.after(none);
    none.hidden = !search || tags.some((tag) => !tag.hidden);
}

/**
 * Type to filter, Enter picks the first match, Escape clears. `tags` is a
 * function because the image editor rebuilds its buttons.
 */
export function bindLabelSearch(
    input: HTMLInputElement, tags: () => HTMLElement[], pick: (tag: HTMLElement) => void,
): void {
    const filter = () => filterLabels(input, tags());
    input.addEventListener('input', filter);
    input.addEventListener('keydown', event => {
        if (event.key === 'Enter') {
            const first = tags().find(tag => !tag.hidden);
            if (first) pick(first);
            input.blur();
        } else if (event.key === 'Escape') {
            input.value = '';
            filter();
            input.blur();
        }
    });
}
