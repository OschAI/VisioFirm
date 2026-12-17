/**
 * Item fields and the Columns shown in the editor.
 *
 * The store keeps one item's response (field values, and on video its
 * events/segments): it loads GET /items/{id}/response, validates through
 * POST response:validate, saves drafts as the person types and saves for
 * real on Approve or Save. The panel renders typed W4 widgets per field,
 * `show_if` visibility, group headers, inline errors and the validation chip
 * beside the save chip. Columns marked "Show in editor" appear above the
 * fields: field-backed ones are editable there; computed and metadata ones
 * are read-only and update as objects are drawn.
 */
import { isTimeline } from './annotypes/registry.js';
import { api, ApiError } from './api.js';
import { h, requireId } from './dom.js';
import { notify, notifyError } from './ui/tray.js';
import type { KeyLayer } from './actions.js';
import { attributeLabel, createFieldWidget, hotkeyOf, nextValue, type FieldWidget } from './fields/index.js';
import { annotations as liveAnnotations } from './globals.js';
import {
    columnLabel, displayColumnValue, effectiveValues, localColumnValue,
    resolveFormat, showIfMatches,
} from './schemaData.js';
import type {
    Annotation, AttributeDef, ColumnDoc, ColumnValueOut, ItemResponseOut, ItemResponseSave,
    JsonValue, ProjectSchemaDocument, TimestampedEvent, ValidationIssue,
} from './types.js';
import { keyCaps } from './ui/keyCaps.js';

const VALIDATE_DELAY_MS = 250;
const SAVE_DELAY_MS = 500;

export interface StoreOptions {
    project: string;
    kind: 'image' | 'video';
    /** The annotations currently in the editor, for live count/aggregate columns. */
    annotations?: () => readonly Annotation[];
    /** The item's metadata from the listing, if any (faster than waiting for the response). */
    onLoaded?: (store: ItemResponseStore) => void;
}

/** One item's response, its validation and its pending saves. */
export class ItemResponseStore {
    schema: ProjectSchemaDocument | null = null;
    itemId: number | null = null;
    set = 0;
    values: Record<string, JsonValue> = {};
    meta: Record<string, JsonValue> = {};
    events: TimestampedEvent[] = [];
    segments: TimestampedEvent[] = [];
    etag: string | null = null;
    schemaVersion: number | null = null;
    issues: ValidationIssue[] = [];
    writable = true;
    loaded = false;
    serverErrors = new Map<string, string>();
    private revision = 0;
    private generation = 0;
    private validateTimer = 0;
    private saveTimer = 0;
    /** The save on its way. The next one waits for it: it comes after it, and checks against what it stored. */
    private underway: Promise<void> = Promise.resolve();
    private listeners = new Set<(origin: string) => void>();
    private annotations: () => readonly Annotation[];

    constructor(private readonly options: StoreOptions) {
        this.annotations = options.annotations ?? (() => []);
    }

    get fields(): AttributeDef[] {
        return this.schema?.fields ?? [];
    }

    get columns(): ColumnDoc[] {
        return this.schema?.columns ?? [];
    }

    get editorColumns(): ColumnDoc[] {
        return this.columns.filter((column) => column.show_in_editor === true);
    }

    get hasFields(): boolean {
        return this.fields.length > 0 || this.editorColumns.length > 0;
    }

    get timelineTasks() {
        return (this.schema?.tasks ?? []).filter((task) => isTimeline(task.type));
    }

    subscribe(listener: (origin: string) => void): () => void {
        this.listeners.add(listener);
        return () => this.listeners.delete(listener);
    }

    private emit(origin: string): void {
        for (const listener of this.listeners) listener(origin);
    }

    async ensureSchema(force = false): Promise<ProjectSchemaDocument> {
        if (!this.schema || force) {
            this.schema = await api.schema.get(this.options.project);
        }
        return this.schema;
    }

    /** Effective values: explicit plus defaults and default_from metadata. */
    effective(): Record<string, unknown> {
        return effectiveValues(this.fields, this.values, this.meta);
    }

    localCtx() {
        return {
            kind: this.options.kind,
            values: this.effective() as Record<string, JsonValue>,
            meta: this.meta,
            annotations: this.annotations(),
            events: this.events,
            segments: this.segments,
            schema: this.schema,
        };
    }

    /** The value a column shows: computed locally when possible, else the server's. */
    columnValue(column: ColumnDoc, serverColumns?: Record<string, ColumnValueOut>): ColumnValueOut | null {
        const local = localColumnValue(column, this.localCtx());
        if (local) return local;
        return serverColumns?.[column.key] ?? null;
    }

    async load(itemId: number, set = 0, { writable = true }: { writable?: boolean } = {}): Promise<boolean> {
        const generation = ++this.generation;
        window.clearTimeout(this.validateTimer);
        window.clearTimeout(this.saveTimer);
        this.validateTimer = 0;
        this.saveTimer = 0;
        await this.ensureSchema();
        let response: ItemResponseOut;
        try {
            response = await api.responses.get(this.options.project, itemId, set);
        } catch (error) {
            if (generation === this.generation) {
                this.loaded = false;
                notifyError('Could not load the fields', error);
            }
            return false;
        }
        if (generation !== this.generation) return false;
        if (response.current_schema_version !== this.schema?.version) {
            try { await this.ensureSchema(true); } catch { /* keep the older schema */ }
        }
        if (generation !== this.generation) return false;
        this.itemId = itemId;
        this.set = set;
        this.writable = writable;
        this.values = { ...(response.values ?? response.fields ?? {}) };
        this.meta = { ...(response.meta ?? {}) };
        this.events = response.events ?? [];
        this.segments = response.segments ?? [];
        this.etag = response.etag;
        this.schemaVersion = response.schema_version;
        this.issues = response.validation ?? [];
        this.serverErrors.clear();
        this.loaded = true;
        this.revision += 1;
        this.emit('load');
        this.options.onLoaded?.(this);
        void this.validateNow().catch(() => {});
        return true;
    }

    clear(): void {
        this.generation += 1;
        window.clearTimeout(this.validateTimer);
        window.clearTimeout(this.saveTimer);
        this.validateTimer = 0;
        this.saveTimer = 0;
        this.itemId = null;
        this.values = {};
        this.meta = {};
        this.events = [];
        this.segments = [];
        this.etag = null;
        this.issues = [];
        this.serverErrors.clear();
        this.loaded = false;
        this.emit('load');
    }

    setValue(key: string, value: unknown, origin = 'field'): void {
        if (!this.writable) return;
        const cleaned = value as JsonValue;
        if (cleaned === undefined || cleaned === null
            || (typeof cleaned === 'string' && cleaned.trim() === '' && ['text', 'select', 'choice', 'date', 'datetime'].includes(this.fieldDef(key)?.type ?? ''))
            || (Array.isArray(cleaned) && cleaned.length === 0)) {
            delete this.values[key];
        } else {
            this.values[key] = cleaned;
        }
        this.serverErrors.delete(key);
        this.revision += 1;
        this.emit(origin);
        this.schedule();
    }

    fieldDef(key: string): AttributeDef | undefined {
        return this.fields.find((defn) => defn.key === key);
    }

    /** Replace the timeline items locally and schedule validation/save. */
    setTimeline(events: TimestampedEvent[], segments: TimestampedEvent[], origin = 'timeline'): void {
        if (!this.writable) return;
        this.events = events;
        this.segments = segments;
        this.revision += 1;
        this.emit(origin);
        this.schedule();
    }

    body(): ItemResponseSave {
        return {
            values: { ...this.values },
            events: this.events.map((item) => ({
                task: item.task, label: item.label, frame: item.frame, values: item.values ?? {},
                ...(item.confidence != null ? { confidence: item.confidence } : {}),
                ...(item.origin ? { origin: item.origin } : {}),
            })),
            segments: this.segments.map((item) => ({
                task: item.task, label: item.label, frame: item.frame, end_frame: item.end_frame ?? null,
                values: item.values ?? {},
                ...(item.confidence != null ? { confidence: item.confidence } : {}),
                ...(item.origin ? { origin: item.origin } : {}),
            })),
            schema_version: this.schemaVersion ?? this.schema?.version ?? 1,
        };
    }

    private schedule(): void {
        if (!this.writable || this.itemId === null) return;
        window.clearTimeout(this.validateTimer);
        window.clearTimeout(this.saveTimer);
        this.validateTimer = window.setTimeout(() => {
            this.validateTimer = 0;
            void this.validateNow().catch(() => {});
        }, VALIDATE_DELAY_MS);
        this.saveTimer = window.setTimeout(() => {
            this.saveTimer = 0;
            if (!this.writable || this.itemId === null) return;
            void this.save({ draft: true }).then((saved) => {
                if (!saved) this.emit('issues');
            }).catch((error: unknown) => { notifyError('Could not save the fields', error); });
        }, SAVE_DELAY_MS);
    }

    /** Validate now (without draft leniency) and update the inline issues. */
    async validateNow(): Promise<ValidationIssue[]> {
        if (this.itemId === null) return this.issues;
        const generation = this.generation;
        const revision = this.revision;
        try {
            const result = await api.responses.validate(this.options.project, this.itemId, this.body(), this.set);
            if (generation !== this.generation || revision !== this.revision) return this.issues;
            this.issues = result.issues;
            this.emit('validation');
            return this.issues;
        } catch (error) {
            if (generation === this.generation) {
                console.error('Could not validate the fields:', error);
            }
            return this.issues;
        }
    }

    /** Save the response; draft allows missing required fields and count mismatches. */
    async save({ draft = false }: { draft?: boolean } = {}): Promise<boolean> {
        if (this.itemId === null) return true;
        if (!this.writable) return true;
        window.clearTimeout(this.saveTimer);
        window.clearTimeout(this.validateTimer);
        this.saveTimer = 0;
        this.validateTimer = 0;
        const itemId = this.itemId;
        const set = this.set;
        const generation = this.generation;
        const revision = this.revision;
        const body = this.body();
        const etag = this.etag;
        const request = this.underway.then(async () => {
            const saved = await api.responses.save(this.options.project, itemId, body, {
                set, draft, ifMatch: draft ? null : generation === this.generation ? this.etag : etag,
            });
            if (generation === this.generation) this.etag = saved.etag ?? this.etag;
            return saved;
        });
        this.underway = request.then(() => {}, () => {});
        this.emit('saving');
        try {
            const saved = await request;
            if (generation !== this.generation) return true;
            this.schemaVersion = saved.schema_version;
            this.meta = { ...(saved.meta ?? this.meta) };
            if (revision === this.revision) {
                this.values = { ...(saved.values ?? saved.fields ?? this.values) };
                this.events = saved.events ?? this.events;
                this.segments = saved.segments ?? this.segments;
                this.issues = saved.validation ?? this.issues;
            }
            this.serverErrors.clear();
            this.emit('saved');
            return true;
        } catch (error) {
            if (generation !== this.generation) return false;
            if (error instanceof ApiError && error.status === 400) {
                const issues = error.context?.issues;
                if (Array.isArray(issues)) {
                    this.issues = issues as ValidationIssue[];
                    this.emit('issues');
                }
                if (!draft) throw error;
            }
            throw error;
        } finally {
            if (generation === this.generation) this.emit('saving');
        }
    }

    /** Whether the item has unsaved field changes waiting for the debounce. */
    get pendingEdit(): boolean {
        return this.saveTimer !== 0;
    }

    /** Save pending edits as a draft before the item changes. */
    async flush(): Promise<void> {
        if (this.itemId === null || !this.writable) return;
        if (!this.pendingEdit) return;
        window.clearTimeout(this.saveTimer);
        this.saveTimer = 0;
        try { await this.save({ draft: true }); } catch (error) { notifyError('Could not save the fields', error); }
    }

    blockingIssues(): ValidationIssue[] {
        return this.issues.filter((issue) => issue.severity === 'blocking');
    }

    warningIssues(): ValidationIssue[] {
        return this.issues.filter((issue) => issue.severity === 'warning');
    }

    /** Issues for an item field (not a timeline item's attributes). A derived count carries a task but no label. */
    fieldIssues(key: string): ValidationIssue[] {
        return this.issues.filter((issue) => issue.field === key && !issue.label);
    }

    /** Issues for one timeline item, by its task and label. */
    timelineIssues(task: string, label: string, field?: string): ValidationIssue[] {
        return this.issues.filter((issue) => (issue.task === task && issue.label === label)
            || (field !== undefined && issue.field === field && issue.task === task));
    }
}

// ---------------------------------------------------------------- rendering

interface FieldRowRefs {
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

/** A small read-only metadata chip list. */
export function metadataChips(meta: Record<string, unknown>): HTMLElement {
    const entries = Object.entries(meta).filter(([, value]) => value !== null && value !== undefined && value !== '');
    if (!entries.length) return h('span', { class: 'ma-muted' }, 'None');
    return h('div', { class: 'ma-meta-chips' }, ...entries.map(([key, value]) =>
        h('span', { class: 'ma-meta-chip' },
            h('b', {}, key), ': ', typeof value === 'object' ? JSON.stringify(value) : String(value))));
}

interface ColumnRefs {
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

// -------------------------------------------------------------- image editor

let imageStore: ItemResponseStore | null = null;
let imageOptions: { project: string; writable: boolean } | null = null;
let fieldsHost: HTMLElement | null = null;
let columnsHost: HTMLElement | null = null;
let metaHost: HTMLElement | null = null;
let tagsHost: HTMLElement | null = null;
let fieldRefs = new Map<string, FieldRowRefs>();
let columnRefs: ColumnRefs[] = [];
let renderFrame = 0;
let loadedKey = '';
let refreshToken = 0;
let currentRefresh: Promise<void> = Promise.resolve();
let serverColumns: Record<string, ColumnValueOut> = {};

function imageWritable(): boolean {
    if (!imageOptions?.writable) return false;
    return !requireId('annotation-view').classList.contains('is-readonly');
}

function renderImageFieldsSection(): void {
    if (!imageStore || !fieldsHost) return;
    const built = buildFieldGroups(imageStore, {
        origin: 'field', disabled: !imageStore.writable, prefix: 'ifld',
    });
    fieldRefs = built.refs;
    fieldsHost.replaceChildren(
        h('h2', { class: 'ma-section-title' }, 'Fields'),
        built.element);
    if (!imageStore.fields.length) fieldsHost.replaceChildren(h('p', { class: 'ma-muted' }, 'No item fields in this project.'));
}

function renderImageColumnsSection(): void {
    if (!imageStore || !columnsHost) return;
    const built = renderColumnsSection(imageStore, {
        disabled: !imageStore.writable, prefix: 'icol', origin: 'column', serverColumns,
    });
    columnRefs = built.refs;
    columnsHost.replaceChildren(built.element);
}

function renderImageTags(): void {
    if (!imageStore || !tagsHost) return;
    const bar = renderTagBar(imageStore, { disabled: !imageStore.writable });
    tagsHost.replaceChildren(bar);
    tagsHost.hidden = bar.childElementCount === 0;
}

function renderImageMeta(): void {
    if (!imageStore || !metaHost) return;
    metaHost.replaceChildren(
        h('h2', { class: 'ma-section-title' }, 'Metadata'),
        metadataChips(imageStore.meta));
}

function updateImageVisibility(): void {
    if (!imageStore) return;
    const values = imageStore.effective();
    for (const { row, defn } of fieldRefs.values()) {
        row.hidden = !showIfMatches(defn, values);
    }
}

function applyImageIssues(): void {
    if (!imageStore) return;
    for (const { row, widget, warning, defn } of fieldRefs.values()) {
        const issues = imageStore.fieldIssues(defn.key);
        const blocking = issues.find((issue) => issue.severity === 'blocking');
        const warn = issues.find((issue) => issue.severity === 'warning');
        widget.setError(blocking ? blocking.message : null);
        warning.textContent = warn && !blocking ? warn.message : '';
        warning.hidden = !warn || Boolean(blocking);
        row.classList.toggle('is-missing', Boolean(blocking));
        row.classList.toggle('is-warning', Boolean(warn) && !blocking);
    }
    applyColumnIssues(imageStore, columnRefs);
    updateValidationChip(imageStore);
}

/** Repaint the live computed columns (cheap; called as objects are drawn). */
export function refreshLiveColumns(): void {
    if (!imageStore || !imageStore.loaded || !imageStore.editorColumns.length) return;
    if (renderFrame) return;
    renderFrame = requestAnimationFrame(() => {
        renderFrame = 0;
        if (imageStore) refreshColumnRefs(columnRefs, imageStore, serverColumns);
    });
}

export function imageResponseStore(): ItemResponseStore | null {
    return imageStore;
}

/** Load the fields of the image open in the editor (call when the image or tab changes). */
export function refreshImageFields(): void {
    if (!imageStore || !imageOptions) return;
    const store = imageStore;
    const token = ++refreshToken;
    const key = document.getElementById('annotation-view')?.classList.contains('show') ? 'open' : 'closed';
    if (key === 'closed') {
        if (loadedKey) {
            currentRefresh = store.flush().then(() => {
                if (token !== refreshToken) return;
                store.clear();
                loadedKey = '';
                updateValidationChip(store);
            });
        } else {
            currentRefresh = Promise.resolve();
        }
        return;
    }
    currentRefresh = (async () => {
        const { currentImageSummary } = await import('./imageBrowser.js');
        const { responseSetId } = await import('./annotationTabs.js');
        if (token !== refreshToken) return;
        const summary = await currentImageSummary();
        if (token !== refreshToken) return;
        if (!summary) {
            if (loadedKey) {
                await store.flush();
                if (token !== refreshToken) return;
                store.clear();
                loadedKey = '';
                updateValidationChip(store);
            }
            return;
        }
        const set = responseSetId();
        const writable = imageWritable();
        const identity = `${summary.id}#${set}`;
        if (identity === loadedKey && store.itemId === summary.id) {
            const changed = store.writable !== writable;
            store.writable = writable;
            if (changed) renderEverything();
            return;
        }
        await store.flush();
        if (token !== refreshToken) return;
        try {
            await store.ensureSchema();
        } catch (error) {
            notifyError('Could not load the project schema', error);
            return;
        }
        if (token !== refreshToken) return;
        const rail = document.getElementById('rail-fields');
        const show = store.hasFields;
        if (rail) rail.hidden = !show;
        if (!show) {
            if (loadedKey) {
                store.clear();
                loadedKey = '';
                updateValidationChip(store);
            }
            return;
        }
        serverColumns = summary.columns ?? {};
        loadedKey = identity;
        const loaded = await store.load(summary.id, set, { writable });
        if (!loaded || token !== refreshToken) return;
        if (rail) rail.hidden = !store.hasFields;
        renderEverything();
    })();
}

function renderEverything(): void {
    if (!imageStore) return;
    const rail = document.getElementById('rail-fields');
    if (rail) rail.hidden = !imageStore.hasFields;
    renderImageColumnsSection();
    renderImageFieldsSection();
    renderImageMeta();
    renderImageTags();
    applyImageIssues();
}

function focusFirstIssue(): void {
    if (!imageStore) return;
    const blocking = imageStore.blockingIssues().find((issue) => issue.field);
    const field = blocking?.field ?? imageStore.warningIssues().find((issue) => issue.field)?.field;
    if (field) {
        const ref = fieldRefs.get(field);
        if (ref) {
            ref.row.scrollIntoView({ block: 'nearest' });
            ref.widget.focus();
        }
    }
}

/** Block Approve/save when any blocking item-field or timeline issue remains. */
export async function blockApproveForFieldIssues(): Promise<boolean> {
    await currentRefresh;
    if (!imageStore || !imageStore.loaded || imageStore.itemId === null) return false;
    if (!imageStore.hasFields && !imageStore.timelineTasks.length) return false;
    const issues = await imageStore.validateNow();
    const blocking = issues.filter((issue) => issue.severity === 'blocking');
    if (!blocking.length) return false;
    const pane = document.getElementById('pane-fields');
    const rail = document.getElementById('rail-fields');
    if (pane && rail && !rail.hidden) {
        const { showPane } = await import('./sidePanel.js');
        showPane('fields');
    }
    applyImageIssues();
    focusFirstIssue();
    const first = blocking[0];
    notify({
        tone: 'error',
        title: 'Fix the fields before approving',
        body: first.message,
    });
    return true;
}

/** Save the item's response; called alongside the annotations on Approve. */
export async function saveImageFieldsForApprove(): Promise<boolean> {
    await currentRefresh;
    if (!imageStore || !imageStore.loaded || imageStore.itemId === null) return true;
    if (!imageStore.writable) return true;
    if (!imageStore.hasFields && !imageStore.timelineTasks.length) return true;
    try {
        await imageStore.save({ draft: false });
        return true;
    } catch (error) {
        if (error instanceof ApiError && error.status === 400) {
            applyImageIssues();
            focusFirstIssue();
            notify({ tone: 'error', title: 'The fields could not be saved', body: error.message });
        } else {
            notifyError('Could not save the fields', error);
        }
        return false;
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

export const imageFieldKeys: KeyLayer = (combo) => fieldKeys(imageStore, combo);

export function initImageFieldPanel(options: { project: string; writable: boolean }): void {
    imageOptions = options;
    imageStore = new ItemResponseStore({
        project: options.project,
        kind: 'image',
        annotations: () => liveAnnotations,
    });
    fieldsHost = document.getElementById('editor-fields');
    columnsHost = document.getElementById('editor-columns');
    metaHost = document.getElementById('editor-meta');
    tagsHost = document.getElementById('tag-bar');
    if (!fieldsHost || !columnsHost) return;

    document.querySelectorAll<HTMLElement>('[data-validation-chip]').forEach((chip) => {
        chip.addEventListener('click', () => {
            if (!imageStore?.hasFields) return;
            void showFieldsPane();
            focusFirstIssue();
        });
    });

    imageStore.subscribe((origin) => {
        if (!imageStore?.loaded) {
            updateValidationChip(imageStore);
            return;
        }
        if (origin === 'load') {
            renderEverything();
            return;
        }
        if (origin === 'saved') {
            updateValidationChip(imageStore);
            return;
        }
        if (origin === 'validation' || origin === 'issues') {
            applyImageIssues();
            return;
        }
        if (origin === 'saving') return;
        if (origin !== 'column') renderImageColumnsSection();
        if (origin !== 'field') renderImageFieldsSection();
        renderImageTags();
        updateImageVisibility();
        applyImageIssues();
    });
    updateValidationChip(imageStore);
    void import('./annotationDrawing.js').then(({ onRedraw }) => onRedraw(refreshLiveColumns));
    window.addEventListener('vf:image-details', () => refreshImageFields());
}

async function showFieldsPane(): Promise<void> {
    const { showPane } = await import('./sidePanel.js');
    showPane('fields');
}
