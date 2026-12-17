/**
 * Shared helpers for the project.json schema: field visibility and defaults,
 * column formats and source labels, and the local column values the editor
 * shows live while objects are drawn.
 */
import { attributeLabel } from './fields/field.js';
import type {
    AggregateColumnSource, Annotation, AttributeDef, ColumnDoc, ColumnFormat, ColumnSource, ColumnValueOut,
    JsonValue, ProjectSchemaDocument, TimestampedEvent,
} from './types.js';

export const FIELD_TYPE_LABELS: Record<string, string> = {
    select: 'Choice',
    choice: 'Choice',
    multi: 'Multi-choice',
    bool: 'Checkbox',
    boolean: 'Checkbox',
    number: 'Number',
    count: 'Count',
    rating: 'Rating',
    text: 'Text',
    date: 'Date',
    datetime: 'Date-time',
};

export const COLUMN_FORMATS: readonly ColumnFormat[] = [
    'text', 'number', 'percent', 'ratio', 'date', 'datetime', 'choice', 'boolean', 'badge',
];

export const SOURCE_LABELS: Record<ColumnSource['type'], string> = {
    field: 'Field',
    meta: 'Metadata',
    count: 'Count',
    agreement: 'Agreement',
    aggregate: 'Aggregate',
    prediction: 'Prediction',
};

export const AGGREGATE_OPS: Array<[string, string]> = [
    ['count', 'Count of items'],
    ['mean', 'Mean of an attribute'],
    ['sum', 'Sum of an attribute'],
    ['min', 'Minimum of an attribute'],
    ['max', 'Maximum of an attribute'],
    ['ratio', 'Share truthy / non-empty'],
    ['text_ratio', 'Share with text'],
    ['text_count', 'Count with text'],
];

export const PREDICTION_STATS: Array<[string, string]> = [
    ['max_confidence', 'Max confidence'],
    ['mean_confidence', 'Mean confidence'],
    ['min_confidence', 'Min confidence'],
    ['count', 'Count of predictions'],
];

/** The format a column uses when its own `format` is left out (mirrors the server). */
export function resolveFormat(column: ColumnDoc, fields: readonly AttributeDef[]): ColumnFormat {
    if (column.format) return column.format;
    const source = column.source;
    if (source.type === 'field') {
        const defn = fields.find((f) => f.key === source.field);
        if (defn) {
            const map: Record<string, ColumnFormat> = {
                select: 'choice', choice: 'choice', multi: 'choice', bool: 'boolean', boolean: 'boolean',
                number: 'number', count: 'number', rating: 'number', text: 'text',
                date: 'date', datetime: 'datetime',
            };
            return map[defn.type] ?? 'text';
        }
        return 'text';
    }
    if (source.type === 'meta') return 'text';
    if (source.type === 'count') return 'number';
    if (source.type === 'agreement') return 'percent';
    if (source.type === 'aggregate') return source.op === 'ratio' || source.op === 'text_ratio' ? 'ratio' : 'number';
    if (source.type === 'prediction') return source.stat === 'count' ? 'number' : 'percent';
    return 'text';
}

export function isNumericFormat(format: string): boolean {
    return format === 'number' || format === 'percent' || format === 'ratio' || format === 'boolean';
}

/** A short description of a column's source, as the Columns table shows it. */
export function sourceLabel(source: ColumnSource, schema?: ProjectSchemaDocument): string {
    const task = (key: string): string => schema?.tasks.find((t) => t.key === key)?.name ?? key;
    const cls = (key: string, name?: string | null): string => (name ? ` · ${name}` : '');
    switch (source.type) {
    case 'field': return `Field · ${source.field}`;
    case 'meta': return `Metadata · ${source.meta}`;
    case 'count': return `Count · ${task(source.task)}${cls(source.task, source.cls)}`;
    case 'agreement':
        return source.task ? `Agreement · ${task(source.task)} across annotators` : `Agreement · ${source.field}`;
    case 'aggregate': {
        const op = source.op.replace(/_/g, ' ');
        const field = source.field ? ` of ${source.field}` : '';
        return `Aggregate · ${task(source.task)}${cls(source.task, source.cls)} · ${op}${field}`;
    }
    case 'prediction':
        return `Prediction · ${task(source.task)} · ${source.stat.replace(/_/g, ' ')}`;
    }
}

export function formatNumber(value: number): string {
    if (Number.isInteger(value)) return String(value);
    return `${Number(value.toPrecision(4))}`;
}

export function formatPercent(value: number): string {
    return `${Math.round(value * 100)}%`;
}

/** Defaults and `default_from` metadata, as the server fills them before validating. */
export function effectiveValues(
    fields: readonly AttributeDef[],
    values: Record<string, unknown>,
    meta: Record<string, unknown> = {},
): Record<string, unknown> {
    const out: Record<string, unknown> = {};
    // Explicit values win and are kept even when a field's show_if later hides it,
    // as the server keeps them in the response.
    for (const defn of fields) {
        const value = values[defn.key];
        if (value !== undefined && value !== null) out[defn.key] = value;
    }
    const applyDefault = (defn: AttributeDef): void => {
        if (defn.default !== undefined && defn.default !== null) {
            out[defn.key] = defn.default;
            return;
        }
        if (!defn.default_from) return;
        const raw = meta[defn.default_from.slice('meta.'.length)];
        const usable = defn.type === 'date' || defn.type === 'datetime' ? typeof raw === 'string'
            : defn.type === 'text' || defn.type === 'select' || defn.type === 'choice' ? typeof raw === 'string'
                : defn.type === 'bool' || defn.type === 'boolean' ? typeof raw === 'boolean'
                    : defn.type === 'number' || defn.type === 'count' || defn.type === 'rating'
                        ? typeof raw === 'number' : false;
        if (raw !== undefined && raw !== null && usable) out[defn.key] = raw;
    };
    // Unconditional defaults first (a show_if target cannot itself be conditional),
    // then conditional defaults whose condition now matches.
    for (const defn of fields) {
        if (!defn.show_if && !(defn.key in out)) applyDefault(defn);
    }
    for (const defn of fields) {
        if (defn.show_if && !(defn.key in out) && showIfMatches(defn, out)) applyDefault(defn);
    }
    return out;
}

/** Whether a field's `show_if` is satisfied by the effective values. */
export function showIfMatches(defn: AttributeDef, values: Record<string, unknown>): boolean {
    const rule = defn.show_if;
    if (!rule) return true;
    const value = values[rule.field];
    if (rule.in !== undefined && rule.in !== null) return Array.isArray(rule.in) && rule.in.includes(value as never);
    return value === rule.equals;
}

/** "Time of day" style label of a column. */
export function columnLabel(column: ColumnDoc | { name: string; key: string }): string {
    return column.name || attributeLabel(column.key);
}

export interface LocalValueContext {
    kind: 'image' | 'video';
    values: Record<string, JsonValue>;
    meta: Record<string, JsonValue>;
    annotations: readonly Annotation[];
    events: readonly TimestampedEvent[];
    segments: readonly TimestampedEvent[];
    schema: ProjectSchemaDocument | null;
}

const truthy = (value: JsonValue | undefined): boolean => {
    if (typeof value === 'boolean') return value;
    if (typeof value === 'number') return value !== 0;
    if (Array.isArray(value) || typeof value === 'string') return value.length > 0;
    return value !== null && value !== undefined && typeof value === 'object';
};

function fieldParts(defn: AttributeDef, value: JsonValue | undefined, fmt: string): ColumnValueOut {
    if (value === undefined || value === null) return { num: null, text: null };
    if (defn.type === 'bool' || defn.type === 'boolean') {
        return { num: value ? 1 : 0, text: value ? 'true' : 'false' };
    }
    if (defn.type === 'number' || defn.type === 'count' || defn.type === 'rating') {
        if (typeof value === 'number') {
            return { num: value, text: fmt === 'percent' ? formatPercent(value) : formatNumber(value) };
        }
        return { num: null, text: String(value) };
    }
    if (defn.type === 'multi') {
        return { num: null, text: Array.isArray(value) ? value.join(', ') : String(value) };
    }
    return { num: null, text: String(value) };
}

function metaParts(value: JsonValue | undefined, fmt: string): ColumnValueOut {
    if (value === undefined || value === null) return { num: null, text: null };
    if (typeof value === 'boolean') return { num: value ? 1 : 0, text: value ? 'true' : 'false' };
    if (typeof value === 'number') return { num: value, text: fmt === 'percent' ? formatPercent(value) : formatNumber(value) };
    if (typeof value === 'object') return { num: null, text: JSON.stringify(value) };
    return { num: null, text: String(value) };
}

function aggregateParts(source: AggregateColumnSource, ctx: LocalValueContext): ColumnValueOut {
    let entries: Array<{ label: string; values: Record<string, JsonValue>; text?: string | null }>;
    if (ctx.kind === 'video') {
        entries = [...ctx.events, ...ctx.segments]
            .filter((item) => item.task === source.task && (!source.cls || item.label === source.cls))
            .map((item) => ({ label: item.label, values: item.values ?? {} }));
    } else {
        entries = ctx.annotations
            .filter((item) => !item.isPreannotation && item.task === source.task
                && (!source.cls || item.label === source.cls))
            .map((item) => ({
                label: item.label,
                values: (item.attributes ?? {}) as Record<string, JsonValue>,
                text: item.text ?? null,
            }));
    }
    const n = entries.length;
    if (source.op === 'count') return { num: n, text: String(n) };
    if (source.op === 'text_count') {
        const count = entries.filter((entry) => entry.text && entry.text.trim()).length;
        return { num: count, text: String(count) };
    }
    if (source.op === 'text_ratio') {
        const count = entries.filter((entry) => entry.text && entry.text.trim()).length;
        return { num: n ? count / n : null, text: n ? `${count} / ${n}` : '–' };
    }
    if (!source.field) return { num: null, text: null };
    const numeric: number[] = [];
    let truthyCount = 0;
    for (const entry of entries) {
        const raw = entry.values[source.field];
        if (raw === undefined || raw === null) continue;
        if (truthy(raw)) truthyCount += 1;
        if (typeof raw === 'boolean') numeric.push(raw ? 1 : 0);
        else if (typeof raw === 'number') numeric.push(raw);
    }
    if (source.op === 'ratio') {
        return { num: n ? truthyCount / n : null, text: n ? `${truthyCount} / ${n}` : '–' };
    }
    if (!numeric.length) return { num: null, text: null };
    const value = source.op === 'sum' ? numeric.reduce((a, b) => a + b, 0)
        : source.op === 'min' ? Math.min(...numeric)
            : source.op === 'max' ? Math.max(...numeric)
                : numeric.reduce((a, b) => a + b, 0) / numeric.length;
    return { num: value, text: formatNumber(value) };
}

/**
 * The value of a column computed from what the editor has in memory, or null
 * when only the server knows it (agreement and prediction statistics).
 */
export function localColumnValue(column: ColumnDoc | { source: ColumnSource; format?: ColumnFormat | null },
                                ctx: LocalValueContext): ColumnValueOut | null {
    const source = column.source;
    const fmt = column.format ?? resolveFormat({ key: 'x', name: 'x', source } as ColumnDoc, ctx.schema?.fields ?? []);
    if (source.type === 'field') {
        const defn = ctx.schema?.fields.find((f) => f.key === source.field);
        if (!defn) return null;
        return fieldParts(defn, ctx.values[source.field], fmt);
    }
    if (source.type === 'meta') return metaParts(ctx.meta[source.meta], fmt);
    if (source.type === 'count') {
        const count = ctx.kind === 'video'
            ? [...ctx.events, ...ctx.segments].filter((item) => item.task === source.task
                && (!source.cls || item.label === source.cls)).length
            : ctx.annotations.filter((item) => !item.isPreannotation && item.task === source.task
                && (!source.cls || item.label === source.cls)).length;
        return { num: count, text: String(count) };
    }
    if (source.type === 'aggregate') return aggregateParts(source, ctx);
    return null;
}

/** How a stored column value reads in the grid or editor. */
export function displayColumnValue(value: ColumnValueOut | undefined | null, format: ColumnFormat | string): string {
    if (!value || (value.num === null && value.text === null)) return '';
    if (value.text !== null && value.text !== undefined) return value.text;
    if (value.num === null || value.num === undefined) return '';
    if (format === 'percent') return formatPercent(value.num);
    return formatNumber(value.num);
}
