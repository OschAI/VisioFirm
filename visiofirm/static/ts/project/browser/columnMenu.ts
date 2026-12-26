/** The Columns menu: show, hide and drag columns, cards per row, reset. */
import { h, initPopover, requireId } from '../../core/dom.js';
import { project } from '../../core/api/paths.js';
import { allColumns, customColumns, menuOrder, PROJECT, type GridColumn } from './columns.js';
import { changeView, view } from './view.js';

const MAX_CUSTOM = 10;
const keyAt = ({ target }: Event): string | null =>
    (target instanceof Element && target.closest<HTMLElement>('li[data-key]')?.dataset.key) || null;
/** Show those of `order` that `on` picks. */
const show = (order: GridColumn[], on: (column: GridColumn) => boolean): void =>
    changeView({ columns: order.filter(on).map(({ key }) => key) });

function menuItem(column: GridColumn, needle: string): HTMLElement {
    const box = h('input', {
        type: 'checkbox', checked: view.columns.includes(column), disabled: column.locked, 'data-key': column.key,
        onchange: () => show(menuOrder(view.columns), (other) => (other === column ? box.checked : view.columns.includes(other))),
    });
    return h('li', {
        class: column.locked ? 'is-locked' : '', draggable: 'true', 'data-key': column.key,
        hidden: Boolean(needle) && !column.label.toLowerCase().includes(needle),
    }, h('span', { class: 'vb-grip', 'aria-hidden': 'true' }, '⋮⋮'),
    h('label', {}, h('span', { class: 'vf-switch vf-switch--sm' }, box, h('span', {})), column.label));
}

export function renderColumnMenu(): void {
    const order = menuOrder(view.columns);
    const needle = requireId<HTMLInputElement>('columns-search').value.trim().toLowerCase();
    const items = (custom: boolean) => order.filter((column) => Boolean(column.custom) === custom).map((column) => menuItem(column, needle));
    const builtins = items(false);
    requireId('columns-list').replaceChildren(
        h('li', { class: 'vb-columns__group' }, h('span', {}, `Built-in · ${builtins.length}`)),
        ...builtins,
        h('li', { class: 'vb-columns__group' }, h('span', {}, `Custom · ${customColumns().length} of ${MAX_CUSTOM}`),
            h('a', { href: `${project(PROJECT)}/settings#tasks`, class: 'vb-columns__manage' }, 'Manage')),
        ...items(true));
    requireId('columns-count').textContent = `${view.columns.length}/${allColumns().length}`;
    requireId('per-row').textContent = view.perRow === null ? 'Auto' : String(view.perRow);
    requireId('per-row-row').hidden = view.list;
}

/** `cardsPerRow` has the cards that fit now, to count on from. */
export function initColumnMenu(cardsPerRow: () => number): void {
    initPopover(requireId('columns-popover'));
    const list = requireId('columns-list');
    let dragged: string | null = null;
    list.addEventListener('dragstart', (event) => { dragged = keyAt(event); });
    list.addEventListener('dragover', (event) => event.preventDefault());
    list.addEventListener('drop', (event) => {
        event.preventDefault();
        const target = keyAt(event);
        const moved = allColumns().find((column) => column.key === dragged);
        dragged = null;
        if (!moved || !target || moved.key === target) return;
        const order = menuOrder(view.columns).filter((column) => column !== moved);
        const at = order.findIndex((column) => column.key === target);
        if (at >= 0) order.splice(at, 0, moved);
        show(order, (column) => view.columns.includes(column));
    });
    requireId('columns-search').addEventListener('input', renderColumnMenu);
    const step = (delta: number): void =>
        changeView({ per_row: Math.min(12, Math.max(2, (view.perRow ?? cardsPerRow()) + delta)) });
    requireId('per-row-less').addEventListener('click', () => step(-1));
    requireId('per-row-more').addEventListener('click', () => step(1));
    requireId('columns-reset').addEventListener('click', () => changeView({ columns: [], per_row: null }));
}
