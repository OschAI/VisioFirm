/**
 * The image browser's structured filter builder.
 *
 * Rules combine with AND/OR groups (nested one level or more) over class,
 * attribute, tag, annotator, reviewer, status, stage, confidence, agreement,
 * comments, size, origin, updated range, similarity, split, item fields and
 * metadata. Applying writes the tree to the URL and the saved grid view, and
 * the grid reloads through `filter=`.
 */
import { errorText, h, initPopover, queryAll, requireId } from '../../core/dom.js';
import type { FilterGroup, FilterRule, ProjectSchemaDocument } from '../../core/types.js';
import { initSelects } from '../../ui/select.js';
import { enhanceStepper } from '../../ui/stepper.js';
import { cleanTree } from './filterCheck.js';
import { selectOf, valueControl } from './filterControls.js';
import { defaultRule, indexSchema, isGroup, operatorsFor, RULE_FIELDS, withOperator } from './filterRules.js';
import { countRules, describe } from './filterText.js';

export interface FilterBuilder {
    setSchema(schema: ProjectSchemaDocument): void;
    setTree(tree: FilterGroup | null): void;
}

const nothing = (): FilterGroup => ({ op: 'and', rules: [] });
const smallButton = (look: string, onclick: () => void, ...content: Array<Node | string>): HTMLElement =>
    h('button', { type: 'button', class: `vf-btn vf-btn--sm ${look}`, onclick }, ...content);
const removeButton = (label: string, onclick: () => void): HTMLElement =>
    h('button', { type: 'button', class: 'vb-fb__remove', 'aria-label': label, onclick }, '×');

/** The filter in force, as chips beside the button; `remove` takes a rule away. */
function showApplied(tree: FilterGroup | null, remove: (index: number) => void): void {
    const count = countRules(tree);
    const badge = requireId('filter-count');
    badge.textContent = String(count);
    badge.hidden = count === 0;
    requireId('filter-btn').classList.toggle('is-active', count > 0);
    const chips = requireId('rule-chips');
    chips.replaceChildren(...(tree?.rules ?? []).map((child, index) => h('span', { class: 'vb-filter-chip vb-rule-chip' },
        h('span', {}, describe(child)),
        h('button', { type: 'button', 'aria-label': `Remove filter ${describe(child)}`, onclick: () => remove(index) }, '×'))));
    chips.hidden = !tree?.rules.length;
}

export function createFilterBuilder(onChange: (tree: FilterGroup | null) => void): FilterBuilder {
    const panel = requireId('filter-panel');
    const close = initPopover(requireId('filter-builder'));
    let schema = indexSchema(null);
    /** The tree in force, and the one in the panel. */
    let applied: FilterGroup | null = null;
    let draft = nothing();

    function apply(tree: FilterGroup | null): void {
        setTree(tree);
        onChange(applied);
    }

    function setTree(tree: FilterGroup | null): void {
        applied = tree?.rules.length ? tree : null;
        showApplied(applied, (at) => {
            if (applied) apply({ ...applied, rules: applied.rules.filter((_rule, index) => index !== at) });
        });
    }

    function edit(tree: FilterGroup): void {
        draft = tree;
        renderPanel();
    }

    function applyDraft(): void {
        try {
            const tree = cleanTree(draft);
            close();
            apply(tree);
        } catch (error) {
            renderPanel(errorText(error));
        }
    }

    function renderPanel(problem = ''): void {
        panel.replaceChildren(
            h('h2', { class: 'vb-fb__title' }, 'Filter images'),
            h('p', { class: 'vf-hint' }, 'Combine rules with AND or OR; groups nest. Applying also saves the view.'),
            h('div', { class: 'vb-fb__body' }, renderGroup(draft, 0, null)),
            ...(problem ? [h('p', { class: 'vb-fb__error', role: 'alert' }, problem)] : []),
            h('div', { class: 'vb-fb__actions' },
                smallButton('vf-btn--ghost', () => edit(nothing()), 'Clear'),
                smallButton('vf-btn--ghost', close, 'Cancel'),
                smallButton('vf-btn--primary', applyDraft, 'Apply filters')));
        initSelects(panel);
        queryAll<HTMLInputElement>('input[data-stepper]', panel).forEach(enhanceStepper);
    }

    function renderGroup(group: FilterGroup, depth: number, remove: (() => void) | null): HTMLElement {
        const matchButton = (op: 'and' | 'or') => h('button', {
            type: 'button', class: group.op === op ? 'is-active' : '', 'aria-pressed': String(group.op === op),
            onclick: () => {
                group.op = op;
                renderPanel();
            },
        }, op.toUpperCase());
        const children = group.rules.map((child, index) => {
            const removeChild = (): void => {
                group.rules.splice(index, 1);
                renderPanel();
            };
            return isGroup(child) ? renderGroup(child, depth + 1, removeChild) : renderRule(child, removeChild, (rule) => {
                group.rules[index] = rule;
                renderPanel();
            });
        });
        const add = (child: FilterRule | FilterGroup): void => {
            group.rules.push(child);
            renderPanel();
        };
        return h('div', { class: `vb-fb__group${depth > 0 ? ' vb-fb__group--nested' : ''}` },
            h('div', { class: 'vb-fb__group-head' },
                depth === 0 ? h('span', { class: 'vb-fb__match' }, 'Match') : null,
                group.op === 'not' ? null
                    : h('span', { class: 'vb-fb__op', role: 'group', 'aria-label': 'Match' }, matchButton('and'), matchButton('or')),
                h('span', { class: 'vb-fb__spacer' }),
                depth < 2 ? smallButton('vf-btn--ghost', () => add({ op: 'or', rules: [] }), '+ Group') : null,
                remove && removeButton('Remove group', remove)),
            h('div', { class: 'vb-fb__rules' },
                ...(children.length ? children : [h('p', { class: 'vf-hint vb-fb__empty' }, 'No rules yet.')]),
                smallButton('vb-fb__add', () => add(defaultRule('class', schema)),
                    h('i', { class: 'fas fa-plus', 'aria-hidden': 'true' }), 'Rule')));
    }

    function renderRule(rule: FilterRule, remove: () => void, replace: (rule: FilterRule) => void): HTMLElement {
        return h('div', { class: 'vb-fb__rule', 'data-key': rule.key },
            selectOf(RULE_FIELDS, rule.key, 'Filter by', (key) => replace(defaultRule(key, schema))),
            rule.key === 'similarity' ? null
                : selectOf(operatorsFor(rule, schema), rule.op ?? 'eq', 'Operator', (op) => replace(withOperator(rule, op))),
            valueControl(rule, schema, renderPanel),
            removeButton('Remove rule', remove));
    }

    requireId('filter-btn').addEventListener('click', () => {
        if (!panel.hidden) edit(applied ? structuredClone(applied) : nothing());
    });
    showApplied(null, () => undefined);
    return {
        setSchema(next) {
            schema = indexSchema(next);
            if (!panel.hidden) renderPanel();
        },
        setTree,
    };
}
