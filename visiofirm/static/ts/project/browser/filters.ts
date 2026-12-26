/** What the image browser asks the server for: the filter, the search and the sort in force. */
import { isRecord } from '../../core/json.js';
import type { FilterGroup, FilterOp, FilterRule, ImageOrder, ImageQuery, ImageStatus, QueueKind } from '../../core/types.js';
import { ranksImages } from './filterRules.js';

/** A condition set in a column's header. */
export interface ColumnFilter {
    op: FilterOp;
    value: string | string[];
}

interface Filters {
    status: ImageStatus | null;
    queue: QueueKind | null;
    search: string;
    /** Text in the images, on an OCR project. */
    text: string;
    /** The filter builder's tree. */
    rules: FilterGroup | null;
    /** Kept for this visit only. */
    columns: ReadonlyMap<string, readonly ColumnFilter[]>;
    /** An order of the images ("name", "-id"), a token of the server's ("updated"), or "col:<key>", "-col:<key>". */
    sort: string;
    /** The custom columns whose values come with each image. */
    values: string[] | undefined;
}

const state: Filters = {
    status: null, queue: null, search: '', text: '', rules: null, columns: new Map(), sort: 'id', values: undefined,
};
export const filters: Readonly<Filters> = state;

let follow: (change: Partial<Filters>) => Promise<void> = () => Promise.resolve();

/** The best match first, for a filter that finds images by their likeness. */
export const BEST_FIRST = '-similarity';
const unsorted = (): string => (ranksImages(state.rules) ? BEST_FIRST : 'id');

/** Set what is asked for without asking: before the first images are. */
export function setFilters(change: Partial<Filters>): void {
    const before = unsorted();
    Object.assign(state, change);
    // An order picked stays, but for the best match where nothing says any longer what that is.
    const wasUnsorted = change.sort === undefined && state.sort === before;
    if (wasUnsorted || (state.sort === BEST_FIRST && unsorted() !== BEST_FIRST)) state.sort = unsorted();
}

/** Ask for other images; resolves once they are counted. */
export function changeFilters(change: Partial<Filters>): Promise<void> {
    setFilters(change);
    return follow(change);
}

export function followFilters(listener: typeof follow): void {
    follow = listener;
}

/** Set one column's conditions; none takes its filter away. */
export function filterColumn(key: string, conditions: readonly ColumnFilter[]): void {
    const columns = new Map(state.columns);
    if (conditions.length) columns.set(key, conditions);
    else columns.delete(key);
    void changeFilters({ columns });
}

/** A saved sort, as `sort` has it: older ones wrote a descending column "col:-<key>". */
export const sortFrom = (token: string | null | undefined): string => token?.replace(/^col:-/, '-col:') || 'id';

/** The custom column the images are sorted by. */
export function sortedColumn(): { key: string; dir: 'asc' | 'desc' } | null {
    const [, minus, key] = /^(-?)col:(.*)$/.exec(state.sort) ?? [];
    return key === undefined ? null : { key, dir: minus ? 'desc' : 'asc' };
}

/** Sort by a column; upwards, then downwards, then not. */
export function cycleSort(key: string): void {
    const sorted = sortedColumn();
    const next = sorted?.key !== key ? `col:${key}` : sorted.dir === 'asc' ? `-col:${key}` : unsorted();
    void changeFilters({ sort: next });
}

/** Whether a value, of a link or a saved view, is a filter tree. */
export function isFilterGroup(value: unknown): value is FilterGroup {
    return isRecord(value) && ['and', 'or', 'not'].includes(String(value.op)) && Array.isArray(value.rules)
        && value.rules.every((rule: unknown) => isFilterGroup(rule) || (isRecord(rule) && typeof rule.key === 'string'));
}

type Nodes = Array<FilterRule | FilterGroup>;
const allOf = (rules: Nodes): FilterGroup | null => (rules.length ? { op: 'and', rules } : null);

function rulesOf(tree: FilterGroup | null): Nodes {
    if (!tree) return [];
    return tree.op === 'and' ? [...tree.rules] : [tree];
}

/** The filters set in the columns' headers, as the grid and a bulk action both send them. */
const columnRules = (): FilterRule[] => [...state.columns]
    .flatMap(([column, conditions]) => conditions.map(({ op, value }): FilterRule => ({ key: 'col', column, op, value })));

const ORDERS: readonly ImageOrder[] = ['id', '-id', 'name', '-name'];

/** What is in force, as the server takes it. */
export function imageQuery(): ImageQuery {
    const order = ORDERS.find((value) => value === state.sort);
    return {
        order: order ?? 'id',
        sort: order ? undefined : state.sort,
        status: state.status ?? undefined,
        queue: state.queue ?? undefined,
        search: state.search || undefined,
        text: state.text || undefined,
        filter: allOf([...rulesOf(state.rules), ...columnRules()]) ?? undefined,
        columns: state.values,
    };
}

/** The whole filter as one structured tree, for "bulk actions on all matching". */
export function bulkSelection(): { filter: FilterGroup | null; queue: QueueKind | null } {
    const rules = rulesOf(state.rules);
    if (state.status) rules.push({ key: 'status', op: 'eq', value: state.status });
    if (state.search) rules.push({ key: 'filename', op: 'contains', value: state.search });
    if (state.text) rules.push({ key: 'text', op: 'contains', value: state.text });
    rules.push(...columnRules());
    return { filter: allOf(rules), queue: state.queue };
}
