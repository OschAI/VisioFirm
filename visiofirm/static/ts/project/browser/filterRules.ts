/** The rules of the filter builder: what can be asked, with which operators, and what is wrong with one. */
import { dayIso, timeZone } from '../../core/days.js';
import { readConfig } from '../../core/dom.js';
import type { AppConfig, AttributeType, FilterGroup, FilterOp, FilterRule, ProjectSchemaDocument } from '../../core/types.js';

/** A value, and what a person reads for it. */
export type Option<T extends string = string> = readonly [value: T, text: string];
export type FilterNode = FilterRule | FilterGroup;
export const isGroup = (node: FilterNode): node is FilterGroup => 'rules' in node;

export const RULE_FIELDS: readonly Option[] = [
    ['class', 'Class'],
    ['attribute', 'Attribute'],
    ['tag', 'Tag'],
    ['annotator', 'Annotator'],
    ['reviewer', 'Reviewer'],
    ['status', 'Status'],
    ['stage', 'Stage'],
    ['confidence', 'Confidence'],
    ['agreement', 'Agreement'],
    ['comments', 'Comments'],
    ['size', 'Size'],
    ['origin', 'Origin'],
    ['updated', 'Updated'],
    ['similarity', 'Similarity'],
    ['split', 'Split'],
    ['field', 'Item field'],
    ['meta', 'Metadata'],
];

const OPS: Record<string, readonly Option<FilterOp>[]> = {
    class: [['eq', 'is'], ['ne', 'is not']],
    attribute: [['eq', 'equals'], ['ne', 'is not'], ['exists', 'exists']],
    tag: [['has', 'has tag'], ['eq', 'equals'], ['ne', 'is not']],
    annotator: [['eq', 'is'], ['ne', 'is not']],
    reviewer: [['eq', 'is'], ['ne', 'is not']],
    status: [['eq', 'is'], ['ne', 'is not']],
    stage: [['eq', 'is'], ['ne', 'is not']],
    confidence: [['gte', '≥'], ['gt', '>'], ['lte', '≤'], ['lt', '<'], ['eq', '='], ['between', 'between']],
    agreement: [['gte', '≥'], ['lte', '≤'], ['eq', '='], ['between', 'between']],
    comments: [['gte', 'at least'], ['lte', 'at most'], ['eq', 'exactly'], ['exists', 'has any']],
    size: [['gte', '≥'], ['lte', '≤'], ['between', 'between'], ['eq', '=']],
    origin: [['contains', 'contains'], ['eq', 'matches']],
    updated: [['between', 'between']],
    similarity: [['eq', 'similar to']],
    split: [['eq', 'is'], ['ne', 'is not']],
    field: [['eq', 'equals'], ['ne', 'is not'], ['has', 'has value'], ['contains', 'contains'], ['gte', '≥'], ['lte', '≤'], ['exists', 'exists']],
    meta: [['eq', 'equals'], ['contains', 'contains'], ['exists', 'exists']],
};

/** By a field's type, those the server takes. */
const FIELD_OPERATORS = readConfig<AppConfig>().fieldOperators;

export const OP_SYMBOL: Record<FilterOp, string> = {
    eq: '=', ne: '≠', in: 'in', not_in: 'not in', gte: '≥', gt: '>', lte: '≤', lt: '<',
    between: 'between', contains: 'contains', has: 'has', exists: 'exists',
};

/** What a project's rules can be about. */
export interface SchemaIndex {
    classes: string[];
    attributes: readonly Option[];
    fields: readonly Option[];
    fieldTypes: Map<string, AttributeType>;
}

export function indexSchema(schema: ProjectSchemaDocument | null): SchemaIndex {
    const classes = new Set<string>();
    const attributes = new Set<string>();
    for (const task of schema?.tasks ?? []) {
        for (const cls of task.classes ?? []) {
            classes.add(cls.name);
            for (const attr of cls.attributes ?? []) attributes.add(attr.key);
        }
    }
    const fields = (schema?.fields ?? []).map((field): Option => [field.key, field.key]);
    const fieldTypes = new Map((schema?.fields ?? []).map((field) => [field.key, field.type]));
    return {
        classes: [...classes],
        attributes: [...attributes].map((key): Option => [key, key]),
        fields,
        fieldTypes,
    };
}

/** What the builder offers for a rule. A rule from a saved view or a link may have another one: it is shown, too. */
export function operatorsFor(rule: FilterRule, schema: SchemaIndex): readonly Option<FilterOp>[] {
    const all = OPS[rule.key] ?? [['eq', '=']];
    const type = rule.key === 'field' ? schema.fieldTypes.get(rule.name ?? '') : undefined;
    const taken = type && FIELD_OPERATORS?.[type];
    const offered = taken ? all.filter(([op]) => taken.includes(op)) : all;
    const op = rule.op ?? 'eq';
    return offered.some(([value]) => value === op) ? offered : [...offered, [op, OP_SYMBOL[op]]];
}

/**
 * A similarity rule as it begins. An example image scores high with those like it; a text scores
 * 0.2 to 0.3 with the images it describes and little less with the others, so no least score
 * tells them apart: the images nearest to a text are counted instead.
 */
export const LIKE_IMAGE = { image: '', min_score: 0.3 };
export const LIKE_TEXT = { text: '', limit: 20 };

/**
 * Whether a filter says one order of likeness, as the server does (`-similarity`): it has one similarity
 * rule, and not under a "not".
 */
export function ranksImages(tree: FilterNode | null): boolean {
    const rules = (node: FilterNode, denied: boolean): boolean[] => {
        if (!isGroup(node)) return node.key === 'similarity' ? [denied] : [];
        return node.rules.flatMap((each) => rules(each, denied || node.op === 'not'));
    };
    const found = tree ? rules(tree, false) : [];
    return found.length === 1 && !found[0];
}

export function defaultRule(key: string, schema: SchemaIndex): FilterRule {
    const today = new Date();
    const weekAgo = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 6);
    switch (key) {
        case 'class': return { key, op: 'eq', value: schema.classes[0] ?? '' };
        case 'attribute': return { key, op: 'eq', name: schema.attributes[0]?.[0] ?? '', value: '' };
        case 'tag': return { key, op: 'has', value: '' };
        case 'annotator': case 'reviewer': return { key, op: 'eq', value: '' };
        case 'status': return { key, op: 'eq', value: 'done' };
        case 'stage': return { key, op: 'eq', value: 'submitted' };
        case 'confidence': return { key, op: 'gte', value: 0.5 };
        case 'agreement': return { key, op: 'gte', value: 0.5, target: 'agreement' };
        case 'comments': return { key, op: 'gte', value: 1 };
        case 'size': return { key, op: 'gte', dimension: 'width', value: 64 };
        case 'origin': return { key, op: 'contains', value: 'model' };
        case 'updated': return { key, op: 'between', value: [dayIso(weekAgo), dayIso(today)], tz: timeZone };
        case 'similarity': return { key, op: 'eq', ...LIKE_IMAGE };
        case 'split': return { key, op: 'eq', value: 'train' };
        case 'field': {
            const name = schema.fields[0]?.[0] ?? '';
            return { key, op: schema.fieldTypes.get(name) === 'multi' ? 'has' : 'eq', name, value: '' };
        }
        case 'meta': return { key, op: 'eq', name: '', value: '' };
        default: return { key, op: 'eq', value: '' };
    }
}

/** The two ends of a "between" rule; `fallback` where one is missing. */
export function pairOf<T>({ value }: FilterRule, fallback: T): [unknown, unknown] | [T, T] {
    return Array.isArray(value) ? [value[0] ?? fallback, value[1] ?? fallback] : [fallback, fallback];
}

/** A rule with another operator, and its value in the shape that one takes. */
export function withOperator(rule: FilterRule, op: FilterOp): FilterRule {
    if (op === 'exists') return { ...rule, op, value: true };
    if (op === 'between') {
        if (Array.isArray(rule.value)) return { ...rule, op };
        const current = Number(rule.value);
        return { ...rule, op, value: Number.isFinite(current) ? [current, current] : [0, 0] };
    }
    return { ...rule, op, value: typeof rule.value === 'object' ? pairOf(rule, '')[0] : rule.value };
}

