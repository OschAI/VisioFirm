/** The fields and columns of the open video in the sidebar, what is wrong with them, and saving them with its events and segments. */
import { queryAll, requireId } from '../../core/dom.js';
import { applyColumnIssues, metadataChips, renderColumnsSection } from '../../editor/shared/editorColumns.js';
import { buildFieldGroups, updateValidationChip } from '../../editor/shared/itemFields.js';
import { showIfMatches } from '../../ui/fields/field.js';
import { failedLine } from '../../ui/listState.js';
import { notify, notifyError } from '../../ui/tray.js';
import { clip } from '../state/clip.js';
import { writable } from '../state/page.js';
import { requestTimeline } from '../state/redraw.js';
import { renderItemPanel, showItemIssues } from './itemPanel.js';
import { hideHint } from './marking.js';
import { FINAL_ANSWERS } from '../../editor/shared/itemResponse.js';
import { beginSegment, followPicked, hasAnswers, itemStore, itemsOf, onPicked, pickItem, timelineTasks } from './store.js';

let fieldRefs: ReturnType<typeof buildFieldGroups>['refs'] = new Map();
let columnRefs: ReturnType<typeof renderColumnsSection>['refs'] = [];

function renderFields(): void {
    const built = buildFieldGroups(itemStore, { origin: 'field', disabled: !itemStore.writable, prefix: 'vifld' });
    fieldRefs = built.refs;
    requireId('video-fields').replaceChildren(built.element);
}

function renderColumns(): void {
    const built = renderColumnsSection(itemStore, { disabled: !itemStore.writable, prefix: 'vicol', origin: 'column' });
    columnRefs = built.refs;
    requireId('video-columns').replaceChildren(built.element);
}

function showIssues(): void {
    for (const { row, widget, warning, defn } of fieldRefs.values()) {
        const issues = itemStore.fieldIssues(defn.key);
        const blocking = issues.find((issue) => issue.severity === 'blocking');
        const warn = blocking ? undefined : issues.find((issue) => issue.severity === 'warning');
        widget.setError(blocking?.message ?? null);
        warning.textContent = warn?.message ?? '';
        warning.hidden = !warn;
        row.classList.toggle('is-missing', Boolean(blocking));
        row.classList.toggle('is-warning', Boolean(warn));
    }
    applyColumnIssues(itemStore, columnRefs);
    updateValidationChip(itemStore);
}

function renderAll(): void {
    requireId('video-fields-panel').hidden = !hasAnswers();
    renderColumns();
    renderFields();
    requireId('video-meta').replaceChildren(metadataChips(itemStore.meta));
    showIssues();
    renderItemPanel();
}

/** Go to what an issue is about. */
function openIssue(issue: { task?: string | null; label?: string | null; field?: string | null }): void {
    const kind = timelineTasks().find((task) => task.key === issue.task)?.type;
    if (issue.label && (kind === 'event' || kind === 'segment')) {
        const item = itemsOf(kind).find(({ task, label }) => task === issue.task && label === issue.label);
        if (item) {
            pickItem({ kind, item });
            return;
        }
    }
    const field = issue.field ? fieldRefs.get(issue.field) : undefined;
    if (!field) return;
    field.row.scrollIntoView({ block: 'nearest' });
    field.widget.focus();
}

const isAnswered = (): boolean => itemStore.loaded && Boolean(itemStore.itemId) && hasAnswers();

/** Validate the answers; show and focus the first blocking issue and return false when blocked. */
export async function validateFields(): Promise<boolean> {
    if (!isAnswered()) return true;
    const issues = await itemStore.validateNow();
    showIssues();
    showItemIssues();
    const blocking = issues.find((issue) => issue.severity === 'blocking');
    if (!blocking) return true;
    openIssue(blocking);
    notify({ tone: 'error', title: 'Fix the fields before saving', body: blocking.message });
    return false;
}

/** Save the answers for real (no draft leniency); false when the server does not have them. */
export async function saveFields(): Promise<boolean> {
    if (!isAnswered()) return true;
    if (await itemStore.save({ draft: false })) return true;
    const issue = itemStore.blockingIssues()[0];
    if (issue) openIssue(issue);
    return false;
}

/** Save the answers as they are, whatever is still wrong with them. */
export const saveDraftFields = (): Promise<boolean> => itemStore.flush();

/** The store changed: `origin` says how. */
function follow(origin: string): void {
    switch (origin) {
        case 'saving':
            return;
        case 'load':
            pickItem(null);
            renderAll();
            break;
        case 'validation':
        case 'issues':
            showIssues();
            showItemIssues();
            return;
        case 'timeline':
            renderItemPanel();
            updateValidationChip(itemStore);
            break;
        case 'saved':
            followPicked();
            updateValidationChip(itemStore);
            break;
        case 'timeline-edit':
            updateValidationChip(itemStore);
            break;
        default: {
            // A field or a column was filled in: the control it was typed into stays.
            if (origin !== 'column') renderColumns();
            if (origin !== 'field') renderFields();
            const values = itemStore.effective();
            for (const { row, defn } of fieldRefs.values()) row.hidden = !showIfMatches(defn, values);
            showIssues();
            return;
        }
    }
    requestTimeline();
}

export function initFields(): void {
    itemStore.subscribe(follow);
    onPicked(renderItemPanel);
    for (const chip of queryAll('[data-validation-chip]')) {
        chip.addEventListener('click', () => {
            const issue = itemStore.blockingIssues()[0] ?? itemStore.warningIssues()[0];
            if (issue) openIssue(issue);
        });
    }
}

/** Said once: in the panel of the fields, or in a note where the video has none, or it is not known yet. */
function sayNotLoaded(videoId: number, error: unknown): void {
    const retry = (): void => { if (clip.id === videoId) void loadFields(videoId); };
    if (!itemStore.hasFields) {
        notifyError('Could not load the fields', error, { retry });
        return;
    }
    requireId('video-fields-panel').hidden = false;
    requireId('video-fields').replaceChildren(failedLine('the fields', retry));
}

/** Load the fields and timeline items of the video open in the editor. */
export async function loadFields(videoId: number): Promise<void> {
    try {
        await itemStore.ensureSchema();
        if (await itemStore.load(videoId, FINAL_ANSWERS, { writable })) renderAll();
    } catch (error) {
        if (clip.id === videoId) sayNotLoaded(videoId, error);
    }
}

/** The video is being left: its answers and timeline are saved, and gone from view before the next video's come. */
export async function leaveFields(): Promise<void> {
    beginSegment(null);
    hideHint();
    await itemStore.leave();
    itemStore.clear();
}
