/**
 * One item's response: the values of its fields and, on a video, its events
 * and segments, with their validation and their saves.
 *
 * The store keeps one item's response (field values, and on video its
 * events/segments): it loads GET /items/{id}/response, validates through
 * POST response:validate, saves drafts as the person types and saves for
 * real on Approve or Save. The saves go through the editors' own (saves.ts):
 * answers that are not stored count as unsaved, are sent again, and are there
 * when their item is opened again.
 */
import { isTimeline } from '../../core/annotypes/registry.js';
import { api, ApiError } from '../../core/api.js';
import { isJson, jsonValues, plainText } from '../../core/json.js';
import { latest } from '../../core/latest.js';
import { notifyError } from '../../ui/tray.js';
import { effectiveValues, localColumnValue } from '../../ui/fields/schema.js';
import { whoseStays } from './conflict.js';
import { forgetLost, overOwn } from './lostAnswers.js';
import { changedSince, discardEdits, forgetFailure, markOf, noteEdit, retryable, showAnswersOf, trackSave, unsavedEdits } from './saves.js';
import type {
    Annotation, AttributeDef, ColumnDoc, ColumnValueOut, ItemResponseOut, ItemResponseSave,
    JsonValue, ProjectSchemaDocument, TimestampedEvent, ValidationIssue,
} from '../../core/types.js';

const VALIDATE_DELAY_MS = 250;
const SAVE_DELAY_MS = 500;

/** Whose answers of an item these are: its final ones, or those of a person's own pass. */
export interface AnswerSet {
    /** Tells them from the item's others. */
    name: string;
    /** What the server has them under; null for a pass that has not started. */
    id: () => number | null;
    /** Start the pass, unless it has. */
    start: () => Promise<number>;
    /** Whether a draft may start it. */
    mayStart: () => boolean;
}

/** The answers kept under this id. */
export const answerSet = (id: number): AnswerSet =>
    ({ name: String(id), id: () => id, start: () => Promise.resolve(id), mayStart: () => true });
export const FINAL_ANSWERS = answerSet(0);

export interface StoreOptions {
    project: string;
    kind: 'image' | 'video';
    /** The annotations currently in the editor, for live count/aggregate columns. */
    annotations?: () => readonly Annotation[];
    /** The item's metadata from the listing, if any (faster than waiting for the response). */
    onLoaded?: (store: ItemResponseStore) => void;
    /** What the item that is loaded is called. */
    itemName: () => string;
}

/** An item's answers as they were left, and the server's version they are based on. */
type Kept = Pick<ItemResponseStore, 'values' | 'events' | 'segments' | 'etag' | 'schemaVersion'>;

/** What the server's version of the answers goes by. */
const contentOf = ({ values, events = [], segments = [] }: ItemResponseSave): string => plainText([values,
    ...[events, segments].map((marks) => marks.map(({ task, label, frame, end_frame, values: own, confidence }) =>
        plainText({ task, label, frame, end_frame, own, confidence })).sort())]);

/** One item's response, its validation and its pending saves. */
export class ItemResponseStore {
    schema: ProjectSchemaDocument | null = null;
    itemId: number | null = null;
    private of = FINAL_ANSWERS;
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
    /** What the saves of these answers go by. */
    private key = '';
    /** Answers left before the server had them. */
    private readonly kept = new Map<string, Kept>();
    /** The save on its way, and which answers it is of. */
    private sending: { key: string; revision: number; stored: Promise<boolean> } | null = null;
    /** Why the last save did not go through. */
    private failure: unknown = null;
    /** The loads asked for: one that was voided, or overtaken, is not taken in. */
    private loads = latest();
    private validateTimer = 0;
    private saveTimer = 0;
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
            values: jsonValues(this.effective()),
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

    /** Read the answers of an item; with `theirs` in place of the page's own, which stay until the server's are here. False when
     *  something else was asked for meanwhile; one that fails throws, for the page to say so where the fields stand. */
    async load(itemId: number, of: AnswerSet, { writable = true, theirs = false }: { writable?: boolean; theirs?: boolean } = {}): Promise<boolean> {
        const isLatest = this.loads.begin();
        if (!theirs) this.stopTimers();
        await this.ensureSchema();
        const key = `answers:${itemId}#${of.name}`;
        const asked = markOf(key);
        let response: ItemResponseOut;
        try {
            response = await this.read(itemId, of);
        } catch (error) {
            if (!isLatest()) return false;
            if (!theirs) {
                this.loaded = false;
                throw error;
            }
            // One's own are still in the page.
            notifyError('Could not load the fields', error);
            return false;
        }
        if (!isLatest()) return false;
        if (response.current_schema_version !== this.schema?.version) {
            try { await this.ensureSchema(true); } catch { /* keep the older schema */ }
        }
        if (!isLatest()) return false;
        if (theirs) {
            // Edited since: the question is about those edits as well.
            if (changedSince(key, asked)) return false;
            this.stopTimers();
            this.dropOwn(key);
        }
        this.itemId = itemId;
        this.key = key;
        this.values = { ...(response.values ?? response.fields ?? {}) };
        this.meta = { ...(response.meta ?? {}) };
        this.events = response.events ?? [];
        this.segments = response.segments ?? [];
        this.etag = response.etag;
        this.schemaVersion = response.schema_version;
        // Not stored yet, or stored only since the server was asked: the page's own are the newer ones.
        if (unsavedEdits(key) || changedSince(key, asked)) Object.assign(this, this.kept.get(key));
        else {
            this.kept.delete(key);
            forgetLost(key);
        }
        this.issues = response.validation ?? [];
        this.serverErrors.clear();
        this.loaded = true;
        this.revision += 1;
        this.open(of, writable);
        this.emit('load');
        this.options.onLoaded?.(this);
        void this.validateNow().catch(() => {});
        return true;
    }

    /** What the server has of these answers. A pass that has not started has none: of the final ones it takes what is the item's own. */
    private async read(itemId: number, of: AnswerSet): Promise<ItemResponseOut> {
        const id = of.id();
        const response = await api.responses.get(this.options.project, itemId, id ?? 0);
        return id === null ? { ...response, values: {}, events: [], segments: [], etag: null, validation: [] } : response;
    }

    /** The item loaded is in view, with its passes as they are listed now: the save chip speaks of its answers too. */
    open(of: AnswerSet, writable: boolean): void {
        this.of = of;
        this.writable = writable;
        const { key, itemId } = this;
        showAnswersOf(key, {
            name: `${this.hasFields ? 'the fields' : 'the timeline'} of ${this.options.itemName()}`,
            conflict: (refused) => ({
                actions: whoseStays(refused, {
                    expect: (tag) => this.expectEtag(key, tag),
                    takeTheirs: () => {
                        if (this.key === key && itemId !== null) void this.load(itemId, of, { writable, theirs: true });
                        else this.dropOwn(key);
                    },
                }),
            }),
        });
    }

    /** What was answered here and refused is let go of: the server's is taken. */
    private dropOwn(key: string): void {
        forgetFailure(key);
        discardEdits(key);
        this.kept.delete(key);
        forgetLost(key);
    }

    /** What was to be checked and saved soon is not, and a check under way is of answers that are gone. */
    private stopTimers(): void {
        this.generation += 1;
        window.clearTimeout(this.validateTimer);
        window.clearTimeout(this.saveTimer);
        this.validateTimer = 0;
        this.saveTimer = 0;
    }

    /** The next save of these answers is over what the server has under this tag. */
    private expectEtag(key: string, tag: string): void {
        if (this.key === key) this.etag = tag;
        const kept = this.kept.get(key);
        if (kept) kept.etag = tag;
    }

    /** What is still loading is for an item, or a pass, that is no longer in view. */
    voidLoad(): void {
        this.loads.begin();
    }

    /** Which values these are: another number after each edit and each load. */
    get version(): number {
        return this.revision;
    }

    clear(): void {
        this.voidLoad();
        this.stopTimers();
        this.itemId = null;
        this.key = '';
        showAnswersOf('');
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
        const cleaned = isJson(value) ? value : null;
        if (cleaned === undefined || cleaned === null
            || (typeof cleaned === 'string' && cleaned.trim() === '' && ['text', 'select', 'choice', 'date', 'datetime'].includes(this.fieldDef(key)?.type ?? ''))
            || (Array.isArray(cleaned) && cleaned.length === 0)) {
            delete this.values[key];
        } else {
            this.values[key] = cleaned;
        }
        this.serverErrors.delete(key);
        this.noteEdit();
        this.emit(origin);
        this.schedule();
    }

    private noteEdit(): void {
        this.revision += 1;
        if (this.key) noteEdit(this.key);
    }

    fieldDef(key: string): AttributeDef | undefined {
        return this.fields.find((defn) => defn.key === key);
    }

    /** Replace the timeline items locally and schedule validation/save. */
    setTimeline(events: TimestampedEvent[], segments: TimestampedEvent[], origin = 'timeline'): void {
        if (!this.writable) return;
        this.events = events;
        this.segments = segments;
        this.noteEdit();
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
                ...(item.run_id ? { run_id: item.run_id } : {}),
            })),
            segments: this.segments.map((item) => ({
                task: item.task, label: item.label, frame: item.frame, end_frame: item.end_frame ?? null,
                values: item.values ?? {},
                ...(item.confidence != null ? { confidence: item.confidence } : {}),
                ...(item.origin ? { origin: item.origin } : {}),
                ...(item.run_id ? { run_id: item.run_id } : {}),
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
            if (!this.writable || this.itemId === null || this.waits) return;
            void this.save({ draft: true });
        }, SAVE_DELAY_MS);
    }

    /** Validate now (without draft leniency) and update the inline issues. */
    async validateNow(): Promise<ValidationIssue[]> {
        if (this.itemId === null) return this.issues;
        const generation = this.generation;
        const revision = this.revision;
        try {
            const result = await api.responses.validate(this.options.project, this.itemId, this.body(), this.of.id() ?? 0);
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

    /**
     * Save the response, through the save chip: true once the server has it.
     * A draft allows missing required fields and count mismatches. What fails
     * is told, and sent again, as any other save.
     */
    async save({ draft = false }: { draft?: boolean } = {}): Promise<boolean> {
        const { itemId, of, key, revision } = this;
        if (itemId === null || !this.writable) return true;
        window.clearTimeout(this.saveTimer);
        window.clearTimeout(this.validateTimer);
        this.saveTimer = 0;
        this.validateTimer = 0;
        const body = this.body();
        this.emit('saving');
        const stored = trackSave(key, draft ? 'Draft, fields' : 'Fields', draft, async () => {
            try {
                const set = of.id() ?? await of.start();
                const saved = await overOwn(key, () => contentOf(body),
                    () => api.responses.save(this.options.project, itemId, body, { set, draft, ifMatch: this.etagOf(key) }),
                    async () => {
                        const there = await this.read(itemId, of);
                        return { content: contentOf(there), adopt: () => { if (there.etag) this.expectEtag(key, there.etag); } };
                    });
                this.take(key, revision, saved);
            } catch (error) {
                this.failure = error;
                if (this.key === key) this.showRefusal(error);
                throw error;
            }
        });
        const sending = { key, revision, stored };
        this.sending = sending;
        await stored;
        if (this.sending === sending) this.sending = null;
        if (this.key === key) this.emit('saving');
        return stored;
    }

    /** Why the last save failed, for what waits for it: retried with it if it may pass, else told by the save itself. */
    get reason(): unknown {
        return retryable(this.failure) ? this.failure : new Error('Its fields could not be saved');
    }

    private etagOf(key: string): string | null {
        return this.key === key ? this.etag : this.kept.get(key)?.etag ?? null;
    }

    /** The server has the answers of `key` as they were at `revision`: what it made of them is shown, unless they were edited since. */
    private take(key: string, revision: number, saved: ItemResponseOut): void {
        const kept = this.kept.get(key);
        if (kept) kept.etag = saved.etag ?? kept.etag;
        if (this.key !== key) return;
        this.etag = saved.etag ?? this.etag;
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
    }

    /** What the server found wrong with the answers is shown at each. */
    private showRefusal(error: unknown): void {
        const issues = error instanceof ApiError && error.status === 400 ? error.context?.issues : null;
        if (!Array.isArray(issues)) return;
        this.issues = issues as ValidationIssue[];
        this.emit('issues');
    }

    /** They are of a pass that is not to start yet: they stay in the page, as what is drawn in it does. */
    private get waits(): boolean {
        return this.of.id() === null && !this.of.mayStart();
    }

    /** Save what the server lacks as a draft: true once there is nothing it lacks, or that waits for its pass, unless `byHand`. */
    async flush({ byHand = false }: { byHand?: boolean } = {}): Promise<boolean> {
        const { key, revision, sending } = this;
        if (!key || !unsavedEdits(key) || (this.waits && !byHand)) return true;
        return sending?.key === key && sending.revision === revision ? sending.stored : this.save({ draft: true });
    }

    /**
     * The item is being left: what was typed for it is saved, and nothing more
     * is taken, for the next one is in view before its answers are here.
     */
    async leave(): Promise<void> {
        const { key, values, events, segments, etag, schemaVersion } = this;
        if (key) this.kept.set(key, { values, events, segments, etag, schemaVersion });
        const saved = this.flush();
        showAnswersOf('');
        this.voidLoad();
        this.writable = false;
        await saved;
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
