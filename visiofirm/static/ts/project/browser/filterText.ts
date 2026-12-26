/** A filter in words, as its chips say it. */
import { timeZone } from '../../core/days.js';
import type { FilterRule } from '../../core/types.js';
import { isGroup, OP_SYMBOL, RULE_FIELDS, type FilterNode } from './filterRules.js';

function describeRule(rule: FilterRule): string {
    const key = rule.key;
    const label = RULE_FIELDS.find(([value]) => value === key)?.[1] ?? key;
    if (key === 'updated') {
        const pair = Array.isArray(rule.value) ? rule.value : [];
        // Another person's link or view keeps their days; say so.
        const zone = rule.tz ?? 'UTC';
        return `Updated ${String(pair[0] ?? '')} – ${String(pair[1] ?? '')}${zone === timeZone ? '' : ` (${zone})`}`;
    }
    if (key === 'similarity') {
        const target = rule.image ? rule.image : `“${rule.text ?? ''}”`;
        return `Similar to ${target}${rule.limit === undefined ? '' : `, best ${rule.limit}`}`;
    }
    if (key === 'size') return `${label} ${rule.dimension ?? 'area'} ${OP_SYMBOL[rule.op ?? 'eq']} ${String(rule.value)}`;
    if (key === 'agreement') {
        const target = rule.target === 'agreement_ai' ? ' incl. AI' : '';
        return `Agreement${target} ${OP_SYMBOL[rule.op ?? 'eq']} ${String(rule.value)}`;
    }
    if (key === 'attribute' || key === 'field' || key === 'meta') {
        const name = rule.name ?? '';
        if (rule.op === 'exists') return `${label} ${name} ${rule.value === false ? 'missing' : 'set'}`;
        return `${label} ${name} ${OP_SYMBOL[rule.op ?? 'eq']} ${String(rule.value)}`;
    }
    if (rule.op === 'exists') return `${label} ${rule.value === false ? 'none' : 'set'}`;
    return `${label} ${OP_SYMBOL[rule.op ?? 'eq']} ${String(rule.value ?? '')}`;
}

export function describe(node: FilterNode): string {
    if (isGroup(node)) {
        const parts = node.rules.map(describe);
        const joiner = node.op === 'or' ? ' or ' : node.op === 'not' ? ' not ' : ' and ';
        return node.op === 'not' ? `not (${parts[0] ?? ''})` : parts.join(joiner);
    }
    return describeRule(node);
}

export function countRules(node: FilterNode | null): number {
    if (!node) return 0;
    return isGroup(node) ? node.rules.reduce((sum, child) => sum + countRules(child), 0) : 1;
}
