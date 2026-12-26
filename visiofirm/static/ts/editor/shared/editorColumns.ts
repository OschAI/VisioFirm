/**
 * The columns marked "Show in editor", above the item's fields: field-backed
 * ones are editable there; computed and metadata ones are read-only and
 * update as objects are drawn.
 */
import { h } from '../../core/dom.js';
import type { ColumnDoc, ColumnValueOut } from '../../core/types.js';
import { attributeLabel, createFieldWidget, type FieldWidget } from '../../ui/fields/index.js';
import { columnLabel, displayColumnValue, resolveFormat } from '../../ui/fields/schema.js';
import type { ItemResponseStore } from './itemResponse.js';

/** A small read-only metadata chip list. */
export function metadataChips(meta: Record<string, unknown>): HTMLElement {
    const entries = Object.entries(meta).filter(([, value]) => value !== null && value !== undefined && value !== '');
    if (!entries.length) return h('span', { class: 'ma-muted' }, 'None');
    return h('div', { class: 'ma-meta-chips' }, ...entries.map(([key, value]) =>
        h('span', { class: 'ma-meta-chip' },
            h('b', {}, key), ': ', typeof value === 'object' ? JSON.stringify(value) : String(value))));
}

export interface ColumnRefs {
    card: HTMLElement;
    value: HTMLElement;
    widget?: FieldWidget;
    defn: ColumnDoc;
}

function renderColumnCard(store: ItemResponseStore, column: ColumnDoc, options: {
    origin: string; disabled?: boolean; prefix: string;
    serverColumns?: Record<string, ColumnValueOut>;
}): { card: HTMLElement; value: HTMLElement; widget?: FieldWidget; defn: ColumnDoc } {
    const fmt = resolveFormat(column, store.fields);
    const source = column.source;
    const editable = source.type === 'field' ? store.fieldDef(source.field) : undefined;
    if (source.type === 'field' && source.field) {
        const id = `${options.prefix}-col-${column.key}`;
        if (editable) {
            const effective = store.effective();
            const widget = createFieldWidget(editable, effective[source.field], {
                id,
                label: columnLabel(column),
                disabled: options.disabled || !store.writable,
                onChange: (value) => store.setValue(source.field, value, options.origin),
            });
            const value = h('div', { class: 'ma-col__value ma-col__value--edit' }, widget.element);
            const card = h('div', { class: 'ma-col', 'data-column': column.key },
                h('div', { class: 'ma-col__head' },
                    h('strong', {}, columnLabel(column)),
                    attributeLabel(source.field) === columnLabel(column) ? null
                        : h('span', { class: 'ma-col__tag' }, attributeLabel(source.field)),
                    h('span', { class: 'ma-col__badge' }, 'editable')),
                value);
            return { card, value, widget, defn: column };
        }
    }
    const shown = displayColumnValue(store.columnValue(column, options.serverColumns), fmt);
    const value = h('div', { class: 'ma-col__value', 'data-column': column.key }, shown || '–');
    const card = h('div', { class: 'ma-col', 'data-column': column.key },
        h('div', { class: 'ma-col__head' },
            h('strong', {}, columnLabel(column)),
            source.type === 'meta'
                ? h('span', { class: 'ma-col__badge ma-col__badge--meta' }, 'metadata')
                : h('span', { class: 'ma-col__badge' }, 'live')),
        value);
    return { card, value, defn: column };
}

/** Render the editor Columns section; returns refs to update read-only values live. */
export function renderColumnsSection(store: ItemResponseStore, options: {
    disabled?: boolean; prefix: string; origin?: string;
    serverColumns?: Record<string, ColumnValueOut>;
}): { element: HTMLElement; refs: ColumnRefs[] } {
    const refs: ColumnRefs[] = [];
    const cards = store.editorColumns.map((column) => {
        const built = renderColumnCard(store, column, {
            origin: options.origin ?? 'column', disabled: options.disabled, prefix: options.prefix,
            serverColumns: options.serverColumns,
        });
        refs.push({ card: built.card, value: built.value, widget: built.widget, defn: column });
        return built.card;
    });
    const element = h('section', { class: 'ma-editor-columns' },
        h('h2', { class: 'ma-section-title' }, 'Columns shown in the editor'),
        cards.length ? h('div', { class: 'ma-col-grid' }, ...cards)
            : h('p', { class: 'ma-muted' }, 'No columns are shown in the editor yet.'));
    return { element, refs };
}

/** Update the read-only column values without rebuilding the cards. */
export function refreshColumnRefs(refs: readonly ColumnRefs[], store: ItemResponseStore,
                                  serverColumns?: Record<string, ColumnValueOut>): void {
    for (const ref of refs) {
        const source = ref.defn.source;
        if (source.type === 'field' && ref.value.classList.contains('ma-col__value--edit')) continue;
        const fmt = resolveFormat(ref.defn, store.fields);
        const shown = displayColumnValue(store.columnValue(ref.defn, serverColumns), fmt);
        ref.value.textContent = shown || '–';
    }
}

/** Show each editable field column's validation state on its card too. */
export function applyColumnIssues(store: ItemResponseStore, refs: readonly ColumnRefs[]): void {
    for (const ref of refs) {
        const source = ref.defn.source;
        if (source.type !== 'field' || !ref.widget) continue;
        const issues = store.fieldIssues(source.field);
        const blocking = issues.find((issue) => issue.severity === 'blocking');
        const warning = issues.find((issue) => issue.severity === 'warning');
        ref.widget.setError(blocking ? blocking.message : warning?.message ?? null);
        ref.card.classList.toggle('is-missing', Boolean(blocking));
        ref.card.classList.toggle('is-warning', Boolean(warning) && !blocking);
    }
}
