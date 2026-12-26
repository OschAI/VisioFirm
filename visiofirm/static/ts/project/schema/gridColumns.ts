/** The grid columns of the builder: listed, added, changed and removed. */
import { h, requireId } from '../../core/dom.js';
import type { ColumnDoc } from '../../core/types.js';
import { vfConfirm } from '../../ui/dialog.js';
import { resolveFormat, sourceLabel } from '../../ui/fields/schema.js';
import { BUILTIN_KEYS } from '../browser/columns.js';
import { openColumnDialog } from './columnDialog.js';
import { keyFromName, MAX_COLUMNS } from './document.js';
import { iconButton } from './outlineParts.js';
import { schema } from './state.js';
import { change, tell } from './status.js';

export async function addColumn(): Promise<void> {
    const column = await openColumnDialog(schema.working, null);
    if (!column) return;
    const key = column.key || keyFromName(column.name);
    if (BUILTIN_KEYS.has(key)) {
        tell(`"${key}" is a built-in column; choose another key in the column dialog.`, 'error');
    } else if (schema.working.columns.some((other) => other.key === key)) {
        tell(`A column already uses the key "${key}". Choose another key.`, 'error');
    } else {
        change((doc) => doc.columns.push({ ...column, key }));
    }
}

async function editColumn(column: ColumnDoc): Promise<void> {
    const updated = await openColumnDialog(schema.working, column);
    if (updated) change((doc) => { doc.columns = doc.columns.map((other) => (other.key === column.key ? updated : other)); });
}

async function removeColumn({ key, name }: ColumnDoc): Promise<void> {
    const sure = await vfConfirm({
        title: `Remove the ${name} column?`,
        body: 'Its stored values go with it when you save. Sorting and filtering by it stop working too.',
        confirm: 'Remove column',
        danger: true,
    });
    if (sure) change((doc) => { doc.columns = doc.columns.filter((other) => other.key !== key); });
}

const yesOrNo = (value: boolean): HTMLElement => h('td', {}, h('span', { class: value ? 'vf-col-yes' : 'vf-col-no' },
    h('span', { class: 'vf-sr-only' }, value ? 'Yes' : 'No'),
    h('i', { class: `fas ${value ? 'fa-check' : 'fa-minus'}`, 'aria-hidden': 'true' })));

function row(column: ColumnDoc): HTMLElement {
    const { key, name, source } = column;
    return h('tr', { 'data-column': key },
        h('td', {}, h('strong', {}, name), h('code', { class: 'vf-outline-key' }, key)),
        h('td', {}, sourceLabel(source, schema.working)),
        h('td', {}, resolveFormat(column, schema.working.fields)),
        yesOrNo(column.sortable !== false),
        yesOrNo(column.filterable !== false),
        yesOrNo(column.show_in_grid !== false),
        yesOrNo(column.show_in_editor === true),
        h('td', { class: 'vf-col-actions' },
            iconButton('fa-pen', `Edit column ${name}`, 'Edit column', () => void editColumn(column)),
            iconButton('fa-trash', `Remove column ${name}`, 'Remove column', () => void removeColumn(column))));
}

export function renderColumns(): void {
    const { columns } = schema.working;
    requireId('columns-table-body').replaceChildren(...(columns.length ? columns.map(row)
        : [h('tr', {}, h('td', { colspan: '8', class: 'vf-muted' },
            'No custom columns yet. Add up to 10 counts, agreements, aggregates, suggestions, metadata keys or item fields.'))]));
    requireId('columns-count').textContent = `${columns.length} of ${MAX_COLUMNS}`;
    const left = MAX_COLUMNS - columns.length;
    requireId('columns-left').textContent = left > 0 ? `${left} left` : 'Full';
}
