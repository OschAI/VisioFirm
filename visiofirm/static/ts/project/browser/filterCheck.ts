/** The filter as it is sent: without empty groups; throws what a person has to fill in first. */
import type { FilterGroup, FilterRule } from '../../core/types.js';
import { isGroup, type FilterNode } from './filterRules.js';

const NUMERIC = ['confidence', 'agreement', 'comments', 'size'];
const NAMED: Record<string, string> = { attribute: 'attribute', field: 'item field', meta: 'metadata key' };

function cleanSimilarity(rule: FilterRule): FilterRule {
    const byImage = rule.image !== undefined;
    const value = (byImage ? rule.image : rule.text)?.trim() ?? '';
    if (!value) throw new Error('A similarity rule needs an image filename or a text description.');
    const { min_score, limit } = rule;
    if (limit !== undefined && !(Number.isInteger(limit) && limit >= 1 && limit <= 10_000)) {
        throw new Error('A similarity rule keeps 1 to 10,000 images: give a whole number.');
    }
    return { key: rule.key, op: 'eq', ...(byImage ? { image: value } : { text: value }), min_score, limit };
}

function cleanValue({ key, op, value }: FilterRule): unknown {
    if (op === 'exists') return value !== false;
    if (op === 'between') {
        const pair = Array.isArray(value) ? value : [];
        if (pair.length !== 2 || pair.some((item) => item === '' || item === null || item === undefined)) {
            throw new Error(`A ${key} rule needs a start and an end.`);
        }
        return pair;
    }
    if (NUMERIC.includes(key)) {
        if (typeof value !== 'number' || !Number.isFinite(value)) throw new Error(`A ${key} rule needs a number.`);
        return value;
    }
    const clean = typeof value === 'string' ? value.trim() : value;
    if (clean === '' || clean === null || clean === undefined) throw new Error(`A ${key} rule needs a value.`);
    return clean;
}

function cleanRule(rule: FilterRule): FilterRule {
    if (rule.key === 'similarity') return cleanSimilarity(rule);
    const what = NAMED[rule.key];
    if (!what) return { ...rule, value: cleanValue(rule) };
    const name = rule.name?.trim();
    if (!name) throw new Error(`Choose the ${what} to filter on.`);
    return { ...rule, name, value: cleanValue(rule) };
}

function clean(node: FilterNode): FilterNode | null {
    if (!isGroup(node)) return cleanRule(node);
    const rules = node.rules.map(clean).filter((child): child is FilterNode => child !== null);
    if (!rules.length) return null;
    if (node.op !== 'not') return { op: node.op, rules };
    return { op: 'not', rules: [rules.length === 1 ? rules[0] : { op: 'and', rules }] };
}

export function cleanTree(tree: FilterGroup): FilterGroup | null {
    const cleaned = clean(tree);
    if (cleaned === null) return null;
    return isGroup(cleaned) ? cleaned : { op: 'and', rules: [cleaned] };
}
