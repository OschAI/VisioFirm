/**
 * An item's fields in the editor: typed widgets per field with `show_if`
 * visibility, group headers and inline errors, the tag bar, and the
 * validation chip beside the save chip.
 */
import { h } from '../../core/dom.js';
import type { AttributeDef } from '../../core/types.js';
import { attributeLabel, createFieldWidget, hotkeyOf, nextValue, type FieldWidget } from '../../ui/fields/index.js';
import { showIfMatches } from '../../ui/fields/field.js';
import { keyCaps } from '../../ui/keyboard/keyCaps.js';
import type { ItemResponseStore } from './itemResponse.js';

export interface FieldRowRefs {
    row: HTMLElement;
    widget: FieldWidget;
    warning: HTMLElement;
    defn: AttributeDef;
}

function groupsOf(fields: readonly AttributeDef[]): Array<{ name: string; fields: AttributeDef[] }> {
    const groups: Array<{ name: string; fields: AttributeDef[] }> = [];
    for (const defn of fields) {
        const name = defn.group?.trim() || 'Fields';
        let group = groups.find((candidate) => candidate.name === name);
        if (!group) {
            group = { name, fields: [] };
            groups.push(group);
        }
        group.fields.push(defn);
    }
    return groups;
}

export function buildFieldGroups(
    store: ItemResponseStore,
    options: { origin: string; disabled?: boolean; prefix: string; fields?: readonly AttributeDef[] },
): { element: HTMLElement; refs: Map<string, FieldRowRefs>; updateVisibility(): void; applyIssues(): void } {
    const refs = new Map<string, FieldRowRefs>();
    const fields = options.fields ?? store.fields;
    const effective = store.effective();
    const body = h('div', { class: 'ma-field-groups' });
    const disabled = options.disabled || !store.writable;
    for (const group of groupsOf(fields)) {
        const rows: HTMLElement[] = [];
        for (const defn of group.fields) {
            const id = `${options.prefix}-${defn.key}`;
            const label = attributeLabel(defn.key);
            const current = effective[defn.key];
            const widget = createFieldWidget(defn, current, {
                id,
                label,
                disabled,
                onChange: (value) => store.setValue(defn.key, value, options.origin),
            });
            const warning = h('span', { class: 'ma-field__warning', hidden: true });
            const hotkey = hotkeyOf(defn);
            const row = h('div', { class: 'ma-field', 'data-field': defn.key },
                h('label', { class: 'ma-field__label', for: id },
                    h('span', {}, label),
                    defn.required ? h('span', { class: 'ma-field__req', 'aria-hidden': 'true' }, ' *') : null,
                    defn.default_from
                        ? h('span', { class: 'ma-field__badge' }, `from ${defn.default_from}`) : null,
                    hotkey ? keyCaps(hotkey, { className: 'ma-field__key', hidden: true }) : null),
                defn.description ? h('p', { class: 'ma-field__hint' }, defn.description) : null,
                h('div', { class: 'ma-field__control' }, widget.element, warning));
            refs.set(defn.key, { row, widget, warning, defn });
            rows.push(row);
        }
        body.append(h('section', { class: 'ma-field-group', 'data-group': group.name },
            h('h3', { class: 'ma-section-title ma-field-group__title' }, group.name), ...rows));
    }
    const updateVisibility = (): void => {
        const values = store.effective();
        for (const { row, defn } of refs.values()) {
            row.hidden = !showIfMatches(defn, values);
        }
    };
    const applyIssues = (): void => {
        for (const { row, widget, warning, defn } of refs.values()) {
            const issues = store.fieldIssues(defn.key);
            const blocking = issues.find((issue) => issue.severity === 'blocking');
            const warn = issues.find((issue) => issue.severity === 'warning');
            widget.setError(blocking ? blocking.message : null);
            warning.textContent = warn && !blocking ? warn.message : '';
            warning.hidden = !warn || Boolean(blocking);
            row.classList.toggle('is-missing', Boolean(blocking));
            row.classList.toggle('is-warning', Boolean(warn) && !blocking);
        }
    };
    updateVisibility();
    applyIssues();
    return { element: body, refs, updateVisibility, applyIssues };
}

/** Bottom-bar tag chips: choice and multi fields grouped as Tags. */
export function renderTagBar(store: ItemResponseStore, options: { disabled?: boolean }): HTMLElement {
    const fields = store.fields.filter((defn) => (defn.type === 'choice' || defn.type === 'select' || defn.type === 'multi')
        && (defn.group ?? '').trim().toLowerCase() === 'tags');
    const effective = store.effective();
    const disabled = options.disabled || !store.writable;
    const bar = h('div', { class: 'tag-bar__inner' });
    for (const defn of fields) {
        if (!showIfMatches(defn, effective)) continue;
        const current = effective[defn.key];
        const selected = new Set(Array.isArray(current) ? current.map(String) : typeof current === 'string' ? [current] : []);
        const buttons = (defn.options ?? []).map((option) => {
            const on = selected.has(option);
            const button = h('button', {
                type: 'button', class: 'tag-chip vf-btn vf-btn--sm', 'data-value': option,
                'aria-pressed': String(on), disabled,
            }, option);
            button.classList.toggle('is-active', on);
            button.addEventListener('click', () => {
                if (!store.writable) return;
                if (defn.type === 'multi') {
                    const next = new Set(selected);
                    if (next.has(option)) next.delete(option);
                    else next.add(option);
                    store.setValue(defn.key, next.size ? [...next] : undefined, 'tags');
                } else {
                    store.setValue(defn.key, on ? undefined : option, 'tags');
                }
            });
            return button;
        });
        bar.append(h('span', { class: 'tag-bar__field', 'data-field': defn.key },
            h('span', { class: 'tag-bar__label' }, attributeLabel(defn.key)),
            ...buttons));
    }
    return bar;
}

/** The summary chip beside the save chip. */
export function updateValidationChip(store: ItemResponseStore): void {
    const chips = document.querySelectorAll<HTMLElement>('[data-validation-chip]');
    if (!store.loaded || store.itemId === null) {
        chips.forEach((chip) => { chip.hidden = true; });
        return;
    }
    const blocking = store.blockingIssues();
    const warnings = store.warningIssues();
    const hasSchema = store.hasFields || store.timelineTasks.length > 0;
    for (const chip of chips) {
        chip.hidden = !hasSchema;
        if (!hasSchema) continue;
        chip.classList.toggle('is-ok', blocking.length === 0 && warnings.length === 0);
        chip.classList.toggle('is-blocking', blocking.length > 0);
        chip.classList.toggle('is-warning', blocking.length === 0 && warnings.length > 0);
        chip.hidden = false;
        const icon = chip.querySelector('i');
        if (icon) {
            icon.className = blocking.length ? 'fas fa-circle-exclamation'
                : warnings.length ? 'fas fa-triangle-exclamation' : 'fas fa-circle-check';
        }
        const text = chip.querySelector('[data-validation-text]') ?? chip;
        text.textContent = blocking.length
            ? `${blocking.length} field issue${blocking.length === 1 ? '' : 's'}`
            : warnings.length
                ? `${warnings.length} warning${warnings.length === 1 ? '' : 's'}`
                : 'All required fields set';
        chip.dataset.issues = String(blocking.length + warnings.length);
    }
}

/** An item field's hotkey (Shift or Alt with a digit): a yes or no turns, a choice or a rating moves on. */
export function fieldKeys(store: ItemResponseStore | null, combo: string): boolean {
    if (!store?.loaded || !store.writable) return false;
    const defn = store.fields.find((candidate) => hotkeyOf(candidate) === combo);
    const effective = store.effective();
    if (!defn || !showIfMatches(defn, effective)) return false;
    const next = nextValue(defn, effective[defn.key]);
    // Not 'field': the form did not make this change, so it is drawn again.
    if (next !== undefined) store.setValue(defn.key, next, 'hotkey');
    return true;
}
