/** The list's header row, and the chips of the filters set in it. */
import { h, requireId } from '../../core/dom.js';
import type { AttributeDef } from '../../core/types.js';
import { openColumnFilter } from './columnFilter.js';
import { allColumns, type GridColumn } from './columns.js';
import { cycleSort, filterColumn, filters, sortedColumn, type ColumnFilter } from './filters.js';
import { columnsNow } from './fit.js';
import { view } from './view.js';

/** The project's item fields, which some columns show. */
let fields: readonly AttributeDef[] = [];
export function setItemFields(all: readonly AttributeDef[]): void {
    fields = all;
}

function customTitle({ key, label, defn }: GridColumn): HTMLElement {
    if (defn?.sortable === false) return h('span', {}, label);
    const sorted = sortedColumn();
    const dir = sorted?.key === key ? sorted.dir : null;
    return h('button', {
        type: 'button', class: 'vb-head__sort', 'data-sort': key,
        'aria-label': `Sort by ${label}${dir ? ` (${dir === 'asc' ? 'ascending' : 'descending'})` : ''}`,
        onclick: () => cycleSort(key),
    }, `${label}${dir ? (dir === 'asc' ? ' ↑' : ' ↓') : ''}`);
}

function filterButton(column: GridColumn): HTMLElement | null {
    const { key, label, defn } = column;
    if (defn?.filterable === false) return null;
    const source = defn?.source;
    const field = source?.type === 'field' ? fields.find((one) => one.key === source.field) : undefined;
    const button = h('button', {
        type: 'button', class: 'vb-head__filter', 'data-filter-col': key,
        'aria-label': `Filter ${label}`, 'aria-haspopup': 'dialog', 'aria-expanded': 'false',
        onclick: () => openColumnFilter(column, field, button),
    }, h('i', { class: `fas fa-filter${filters.columns.has(key) ? ' is-on' : ''}`, 'aria-hidden': 'true' }));
    return button;
}

/** The header row, sticky inside the scroller, and the tracks its rows share. */
export function renderHeader(): void {
    const head = requireId('image-grid-head');
    const grid = requireId('image-grid');
    const columns = columnsNow();
    head.replaceChildren(...columns.map((column) => (column.custom
        ? h('span', { 'data-col': column.key, class: 'vb-head__custom' }, customTitle(column), filterButton(column))
        : h('span', { 'data-col': column.key }, column.label))));
    head.hidden = !view.list;
    grid.style.setProperty('--vb-columns', columns.map((column) => column.width).join(' '));
    // Every track at its narrowest (a column's first length), and the row's own padding and borders.
    const narrowest = columns.reduce((sum, column) => sum + Number(/\d+/.exec(column.width)?.[0] ?? 0), 54);
    grid.style.setProperty('--vb-width', `${narrowest}px`);
}

function describe(column: GridColumn | undefined, { op, value }: ColumnFilter): string {
    const days = column?.format === 'date' || column?.format === 'datetime';
    if (op === 'gte') return `${days ? 'from' : '≥'} ${value}`;
    if (op === 'lte') return `${days ? 'to' : '≤'} ${value}`;
    if (op === 'contains') return `contains “${value}”`;
    if (op === 'has') return `has “${value}”`;
    if (op === 'ne') return `≠ ${value}`;
    return `: ${[value].flat().join(', ')}`;
}

/** A chip for each filter of a column, with a button that takes it away. */
export function renderFilterChips(): void {
    const host = requireId('column-filters');
    host.replaceChildren(...[...filters.columns].map(([key, conditions]) => {
        const column = allColumns().find((candidate) => candidate.key === key);
        const label = column?.label ?? key;
        return h('span', { class: 'vb-filter-chip', 'data-col': key },
            h('span', {}, `${label} ${conditions.map((one) => describe(column, one)).join(' · ')}`),
            h('button', { type: 'button', 'aria-label': `Remove ${label} filter`, onclick: () => filterColumn(key, []) }, '×'));
    }));
    host.hidden = filters.columns.size === 0;
}
