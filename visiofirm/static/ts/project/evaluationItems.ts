/** The errors of an evaluation, image by image, in a table that sorts by any of its columns. */
import { h } from '../core/dom.js';
import type { ItemErrorCounts } from '../core/types.js';

interface Row {
    key: string;
    filename: string;
    counts: number[];
}
const COUNTS = [['gt', 'GT'], ['pred', 'Pred'], ['tp', 'TP'], ['fp', 'FP'], ['fn', 'FN']];
const BASE_COUNTS = [['bfp', 'Base FP'], ['bfn', 'Base FN']];

export function itemsTable(items: ItemErrorCounts[], baseline: ItemErrorCounts[] | null): HTMLTableElement {
    const keyOf = (item: ItemErrorCounts): string => `${item.item_id}:${item.filename}`;
    const baseByKey = new Map((baseline ?? []).map((item) => [keyOf(item), item]));
    const rows = items.map((item): Row => {
        const other = baseByKey.get(keyOf(item));
        return {
            key: keyOf(item),
            filename: item.filename,
            counts: [item.ground_truth, item.predictions, item.tp, item.fp, item.fn,
                ...(baseline ? [other?.fp ?? 0, other?.fn ?? 0] : [])],
        };
    });
    const counts = baseline ? [...COUNTS, ...BASE_COUNTS] : COUNTS;
    /** Column 0 is the file's name, the others are the counts. */
    let sorted = 1 + COUNTS.findIndex(([col]) => col === 'fp');
    let direction: 1 | -1 = -1;
    const tbody = h('tbody', {});
    const heads = [['filename', 'Image'], ...counts].map(([col, label], index) => h('th', { scope: 'col' }, h('button', {
        type: 'button', class: 'eval-sort', 'data-col': col,
        onclick: () => {
            if (sorted === index) direction = direction === 1 ? -1 : 1;
            else direction = index === 0 ? 1 : -1;
            sorted = index;
            sort();
        },
    }, label)));
    const byName = (a: Row, b: Row): number => a.filename.localeCompare(b.filename);
    function sort(): void {
        heads.forEach((head, index) => {
            if (index === sorted) head.setAttribute('aria-sort', direction === 1 ? 'ascending' : 'descending');
            else head.removeAttribute('aria-sort');
        });
        const order = sorted === 0 ? byName : (a: Row, b: Row) => a.counts[sorted - 1] - b.counts[sorted - 1];
        tbody.replaceChildren(...[...rows].sort((a, b) => order(a, b) * direction || byName(a, b)).map((row) =>
            h('tr', { 'data-item': row.key }, h('td', {}, row.filename), ...row.counts.map((count) => h('td', {}, String(count))))));
    }
    sort();
    return h('table', { class: 'vf-table' }, h('thead', {}, h('tr', {}, ...heads)), tbody);
}
