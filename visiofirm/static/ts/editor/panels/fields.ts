/** The image editor's Fields pane: the fields, columns, tags and metadata of the image in view. */
import type { KeyLayer } from '../../ui/keyboard/actions.js';
import { byId, h, requireId } from '../../core/dom.js';
import { applyColumnIssues, metadataChips, refreshColumnRefs, renderColumnsSection, type ColumnRefs } from '../shared/editorColumns.js';
import { buildFieldGroups, fieldKeys, renderTagBar, updateValidationChip, type FieldRowRefs } from '../shared/itemFields.js';
import { ItemResponseStore, type AnswerSet } from '../shared/itemResponse.js';
import { inView } from '../state/image.js';
import { showIfMatches } from '../../ui/fields/field.js';
import { api } from '../../core/api.js';
import type { ColumnValueOut, ImageSummary, JsonValue } from '../../core/types.js';
import { latest, type IsLatest } from '../../core/latest.js';
import { failedLine, loadingLine } from '../../ui/listState.js';
import { notify, notifyError } from '../../ui/tray.js';

let imageStore: ItemResponseStore | null = null;
/** The image editor around the pane. */
interface ImageHost {
    project: string;
    writable: boolean;
    /** The image in view. */
    shown: () => Promise<ImageSummary | undefined>;
    /** Whose answers the tab in view shows. */
    answers: () => AnswerSet;
    showPane: (name: string) => void;
    onEdit: (listener: () => void) => void;
}

let imageOptions: ImageHost | null = null;
let fieldsHost: HTMLElement | null = null;
let columnsHost: HTMLElement | null = null;
let metaHost: HTMLElement | null = null;
let tagsHost: HTMLElement | null = null;
let fieldRefs = new Map<string, FieldRowRefs>();
let columnRefs: ColumnRefs[] = [];
let renderFrame = 0;
let loadedKey = '';
const refreshes = latest();
/** The image the fields shown are of. */
let fieldsOf = '';
/** The answers of the image before, on their way to the server. */
let leaving: Promise<void> = Promise.resolve();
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

/** The fields shown are another image's: until this one's are here, nobody types in them. */
function lockFields(): void {
    if (!imageStore) return;
    leaving = imageStore.leave();
    for (const host of [fieldsHost, columnsHost, tagsHost]) if (host) host.inert = true;
}

/** Take the fields of an image out of the pane. */
function emptyFields(store: ItemResponseStore): void {
    if (!loadedKey) return;
    store.clear();
    loadedKey = '';
    updateValidationChip(store);
}

/** Load the fields of `filename`, the image open in the editor (call when the image or tab changes). */
function refreshImageFields(filename: string): void {
    if (!imageStore || !imageOptions) return;
    const isLatest = refreshes.begin();
    if (filename !== fieldsOf) lockFields();
    fieldsOf = filename;
    const open = byId('annotation-view')?.classList.contains('show');
    currentRefresh = open ? loadFields(imageStore, imageOptions, isLatest) : leaveFields(imageStore, isLatest);
}

/** Nothing to show the fields of: what was typed is saved first. */
async function leaveFields(store: ItemResponseStore, isLatest: IsLatest): Promise<void> {
    if (!loadedKey) return;
    lockFields();
    await leaving;
    if (isLatest()) emptyFields(store);
}

async function loadFields(store: ItemResponseStore, options: ImageHost, isLatest: IsLatest): Promise<void> {
    const summary = await options.shown();
    if (!isLatest()) return;
    if (!summary) {
        await leaveFields(store, isLatest);
        return;
    }
    const of = options.answers();
    const writable = imageWritable();
    const identity = `${summary.id}#${of.name}`;
    if (identity === loadedKey && store.itemId === summary.id) {
        store.voidLoad();
        const changed = store.writable !== writable;
        store.open(of, writable);
        if (changed) renderEverything();
        return;
    }
    if (store.writable) lockFields();
    await leaving;
    if (!isLatest()) return;
    try {
        await store.ensureSchema();
        if (isLatest()) await showFields(store, summary, { of, writable, identity }, isLatest);
    } catch (error) {
        if (isLatest()) sayNotLoaded(error, isLatest);
    }
}

/** Said once: in the pane, or in a note while another pane, or none, is in view. */
function sayNotLoaded(error: unknown, isLatest: IsLatest): void {
    const retry = (): void => { if (isLatest()) refreshImageFields(fieldsOf); };
    loadedKey = '';
    for (const host of [columnsHost, tagsHost]) host?.replaceChildren();
    if (!fieldsHost) return;
    fieldsHost.inert = false;
    fieldsHost.replaceChildren(failedLine('the fields', retry));
    if (!fieldsHost.checkVisibility()) notifyError('Could not load the fields', error, { retry });
}

/** Which answers are asked for: of the image, of which pass, and whether they may be changed. */
interface Wanted { of: AnswerSet; writable: boolean; identity: string }

async function showFields(store: ItemResponseStore, summary: ImageSummary, { of, writable, identity }: Wanted, isLatest: IsLatest): Promise<void> {
    requireId('rail-fields').hidden = !store.hasFields;
    if (!store.hasFields) {
        emptyFields(store);
        return;
    }
    serverColumns = summary.columns ?? {};
    if (!fieldsHost?.childElementCount) fieldsHost?.replaceChildren(loadingLine('the fields'));
    if (!(await store.load(summary.id, of, { writable })) || !isLatest()) return;
    loadedKey = identity;
    renderEverything();
}

function renderEverything(): void {
    if (!imageStore) return;
    for (const host of [fieldsHost, columnsHost, tagsHost]) if (host) host.inert = false;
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

/** Another number whenever a field of the image in view is edited, or its fields are read again. */
export const fieldsVersion = (): number => imageStore?.version ?? 0;

/**
 * Block Approve/save when any blocking item-field or timeline issue remains.
 * Nothing is checked, or said, once `inView` is false: the fields are another
 * image's by then.
 */
export async function blockApproveForFieldIssues(inView: () => boolean): Promise<boolean> {
    await currentRefresh;
    if (!inView()) return false;
    if (!imageStore || !imageStore.loaded || imageStore.itemId === null) return false;
    if (!imageStore.hasFields && !imageStore.timelineTasks.length) return false;
    const issues = await imageStore.validateNow();
    if (!inView()) return false;
    const blocking = issues.filter((issue) => issue.severity === 'blocking');
    if (!blocking.length) return false;
    const pane = document.getElementById('pane-fields');
    const rail = document.getElementById('rail-fields');
    if (pane && rail && !rail.hidden) {
        imageOptions?.showPane('fields');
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

/** Save the item's response, called alongside the annotations on Approve, which fails with it; those of an image no longer in view were saved when it was left. */
export async function saveImageFieldsForApprove(inView: () => boolean): Promise<void> {
    await currentRefresh;
    if (!inView() || !imageStore?.loaded || imageStore.itemId === null || !imageStore.writable) return;
    if (!imageStore.hasFields && !imageStore.timelineTasks.length) return;
    if (await imageStore.save({ draft: false })) return;
    if (inView()) focusFirstIssue();
    throw imageStore.reason;
}

/** Save what the server lacks of the answers in view, however far they are filled in; `byHand` also starts the pass they are of. */
export const saveImageFields = (options?: { byHand: boolean }): void => void imageStore?.flush(options);

/** Answer the image's final fields that are still empty with these. */
export async function fillFinalFields(answers: Record<string, JsonValue>): Promise<void> {
    const image = await imageOptions?.shown();
    if (!imageOptions || !image || !Object.keys(answers).length) return;
    const { values, schema_version, etag } = await api.responses.get(imageOptions.project, image.id);
    await api.responses.save(imageOptions.project, image.id,
                             { values: { ...answers, ...values }, events: [], segments: [], schema_version }, { draft: true, ifMatch: etag });
    loadedKey = '';
}

export const imageFieldKeys: KeyLayer = (combo) => fieldKeys(imageStore, combo);

export function initImageFieldPanel(options: ImageHost): void {
    imageOptions = options;
    const store = new ItemResponseStore({
        project: options.project,
        kind: 'image',
        annotations: () => inView.annotations,
        itemName: () => fieldsOf,
    });
    imageStore = store;
    fieldsHost = document.getElementById('editor-fields');
    columnsHost = document.getElementById('editor-columns');
    metaHost = document.getElementById('editor-meta');
    tagsHost = document.getElementById('tag-bar');
    if (!fieldsHost || !columnsHost) return;

    document.querySelectorAll<HTMLElement>('[data-validation-chip]').forEach((chip) => {
        chip.addEventListener('click', () => {
            if (!store.hasFields) return;
            options.showPane('fields');
            focusFirstIssue();
        });
    });

    store.subscribe((origin) => {
        if (!store.loaded) {
            updateValidationChip(store);
            return;
        }
        if (origin === 'load') {
            renderEverything();
            return;
        }
        if (origin === 'saved') {
            updateValidationChip(store);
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
    updateValidationChip(store);
    options.onEdit(refreshLiveColumns);
    window.addEventListener('vf:image-details', (event) => {
        refreshImageFields((event as CustomEvent<{ filename: string }>).detail.filename);
    });
}
