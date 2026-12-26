/** The filter tree of the image browser and of bulk actions. */

export type FilterOp =
    | 'eq' | 'ne' | 'in' | 'not_in' | 'gte' | 'gt' | 'lte' | 'lt'
    | 'between' | 'contains' | 'has' | 'exists';

export interface FilterRule {
    key: string;
    op?: FilterOp;
    value?: unknown;
    name?: string;
    column?: string;
    task?: string;
    class?: string;
    dimension?: 'width' | 'height' | 'area' | 'min_side' | 'max_side';
    target?: 'agreement' | 'agreement_ai';
    image?: string;
    text?: string;
    min_score?: number;
    limit?: number;
    kind?: 'any' | 'comment' | 'issue';
    /** updated: the time zone its days are in. */
    tz?: string;
}

export interface FilterGroup {
    op: 'and' | 'or' | 'not';
    rules: Array<FilterRule | FilterGroup>;
}
