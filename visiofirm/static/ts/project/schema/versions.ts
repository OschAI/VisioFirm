/** The list of the schema's versions, under the builder. */
import { h, plural, requireId } from '../../core/dom.js';
import type { SchemaVersionOut } from '../../core/types.js';
import { openVersion } from './jsonTab.js';
import { schema } from './state.js';

function row({ version, current, created_at: created, note, ...counts }: SchemaVersionOut): HTMLElement {
    return h('li', { class: current ? 'is-current' : '', 'data-version': String(version) },
        h('div', { class: 'vf-version-main' },
            h('strong', {}, `Version ${version}`),
            current ? h('span', { class: 'vf-outline-pill' }, 'current') : null,
            h('span', { class: 'vf-muted' }, created ? new Date(created).toLocaleString() : ''),
            note ? h('span', { class: 'vf-version-note' }, note) : null),
        h('span', { class: 'vf-outline-summary' },
            `${plural(counts.tasks, 'task')} · ${plural(counts.fields, 'field')} · ${plural(counts.columns, 'column')}`),
        current ? null : h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', 'aria-label': `View version ${version}`,
            onclick: () => void openVersion(version),
        }, 'View'));
}

export function renderVersions(): void {
    if (!schema.versions.length) return; // there is always one: they are still being read
    requireId('schema-version-count').textContent = String(schema.versions.length);
    requireId('schema-history-list').replaceChildren(...schema.versions.map(row).reverse());
}

/** Say in place of the list that it is being read, or could not be. */
export function versionsSay(line: HTMLElement): void {
    requireId('schema-history-list').replaceChildren(h('li', {}, line));
}
