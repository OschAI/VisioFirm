/**
 * Video timeline events and segments: the lanes under the tracks, the keys
 * that mark them and jump between them (their actions are in main_video.ts) and
 * the sidebar editors for the item's fields and the selected event/segment.
 */
import { isTimeline } from './annotypes/registry.js';
import { ApiError } from './api.js';
import { h } from './dom.js';
import { notify, notifyError } from './ui/tray.js';
import { renderAttributeForm } from './fields/index.js';
import { ItemResponseStore, applyColumnIssues, buildFieldGroups, metadataChips, renderColumnsSection, updateValidationChip, } from './fieldPanel.js';
import { showIfMatches } from './schemaData.js';
import { vfConfirm } from './ui/dialog.js';
import { enhanceSelect } from './ui/select.js';
import { enhanceStepper } from './ui/stepper.js';
import { globals } from './video_globals.js';
let store = null;
let options = null;
let selected = null;
/** Where a held segment began, in frame numbers; null when no segment is being drawn. */
let segmentStart = null;
let fieldRefs = new Map();
let columnRefs = [];
let itemForm = null;
let itemFormItem = null;
let itemIssueBox = null;
export function timelineStore() {
    return store;
}
export function timelineSchema() {
    return store?.schema ?? null;
}
export function timelineEvents() {
    return store?.events ?? [];
}
export function timelineSegments() {
    return store?.segments ?? [];
}
export function timelineSelection() {
    return selected;
}
export function timelinePendingStart() {
    return segmentStart;
}
export function selectTimelineItem(kind, index) {
    selected = { kind, index };
    renderTimelineItemPanel();
    options?.redraw();
}
export function clearTimelineSelection() {
    if (!selected)
        return;
    selected = null;
    renderTimelineItemPanel();
    options?.redraw();
}
/** Timeline event and segment tasks of the current schema. */
export function timelineTasks(kind) {
    const tasks = store?.schema?.tasks ?? [];
    return tasks.filter((task) => task.type === (kind ?? task.type) && isTimeline(task.type));
}
function currentFrameNumber() {
    return globals.frames[globals.currentFrameIndex]?.frame_number ?? 0;
}
export function maxFrameNumber() {
    return globals.frames[globals.frames.length - 1]?.frame_number ?? 0;
}
/** The frame index in `globals.frames` closest to a source frame number. */
export function frameIndexFor(frameNumber) {
    if (!globals.frames.length)
        return 0;
    let best = 0;
    let distance = Infinity;
    globals.frames.forEach((frame, index) => {
        const delta = Math.abs(frame.frame_number - frameNumber);
        if (delta < distance) {
            distance = delta;
            best = index;
        }
    });
    return best;
}
export function timelineLabel() {
    const wanted = globals.selectedClass;
    if (wanted) {
        for (const task of timelineTasks()) {
            if (task.classes.some((cls) => cls.name === wanted))
                return wanted;
        }
    }
    return null;
}
function labelFor(task) {
    const selectedLabel = timelineLabel();
    if (selectedLabel && task.classes.some((cls) => cls.name === selectedLabel))
        return selectedLabel;
    return task.classes[0]?.name ?? null;
}
function taskByKey(key) {
    return store?.schema?.tasks.find((task) => task.key === key);
}
function classAttributes(taskKey, label) {
    return taskByKey(taskKey)?.classes.find((cls) => cls.name === label)?.attributes ?? [];
}
function defaultValues(attrs) {
    const values = {};
    for (const defn of attrs) {
        if (defn.default !== undefined && defn.default !== null)
            values[defn.key] = defn.default;
    }
    return values;
}
// --------------------------------------------------------------- editing
/** Mark an event at the current frame. */
export function markEvent() {
    if (!store?.loaded || !options?.writable)
        return;
    const task = timelineTasks('event')[0];
    if (!task) {
        notify({ tone: 'info', title: 'This project has no event task', body: 'Add an event task in project settings.' });
        return;
    }
    const label = labelFor(task);
    if (!label) {
        notify({ tone: 'warn', title: `The ${task.name ?? task.key} task has no classes`, body: 'Add a class in project settings first.' });
        return;
    }
    const item = {
        id: -Date.now(),
        task: task.key,
        kind: 'event',
        label,
        frame: currentFrameNumber(),
        values: defaultValues(classAttributes(task.key, label)),
        schema_version: store.schema?.version,
        origin: 'human',
    };
    store.events = [...store.events, item];
    selected = { kind: 'event', index: store.events.length - 1 };
    store.setTimeline(store.events, store.segments, 'timeline');
    notify({ tone: 'ok', title: `Event · ${label} at ${(item.frame / Math.max(1, globals.fps)).toFixed(2)} s` });
}
/** The segment's key is held: begin one at this frame. */
export function startSegmentHold() {
    if (segmentStart !== null)
        return;
    if (!store?.loaded || !options?.writable || !timelineTasks('segment').length)
        return;
    segmentStart = currentFrameNumber();
    showHint(`Segment starts at frame ${segmentStart}. Move to the end frame, then let go of the key or press Enter.`);
    options?.redraw();
}
/** The key is let go: close the segment at the current frame. */
export function finishSegmentHold() {
    if (segmentStart === null)
        return;
    const start = segmentStart;
    segmentStart = null;
    if (!store?.loaded || !options?.writable) {
        hideHint();
        options?.redraw();
        return;
    }
    const task = timelineTasks('segment')[0];
    if (!task) {
        hideHint();
        options?.redraw();
        return;
    }
    const label = labelFor(task);
    if (!label) {
        notify({ tone: 'warn', title: `The ${task.name ?? task.key} task has no classes` });
        hideHint();
        options?.redraw();
        return;
    }
    let end = currentFrameNumber();
    if (end <= start) {
        // A tap without moving: take the next frame when there is one.
        const max = maxFrameNumber();
        if (start + 1 <= max)
            end = start + 1;
    }
    if (end <= start) {
        notify({ tone: 'warn', title: 'Move to a later frame while holding the key', body: 'A segment needs an end after its start.' });
        hideHint();
        options?.redraw();
        return;
    }
    const item = {
        id: -Date.now(),
        task: task.key,
        kind: 'segment',
        label,
        frame: start,
        end_frame: end,
        values: defaultValues(classAttributes(task.key, label)),
        schema_version: store.schema?.version,
        origin: 'human',
    };
    store.segments = [...store.segments, item];
    selected = { kind: 'segment', index: store.segments.length - 1 };
    store.setTimeline(store.events, store.segments, 'timeline');
    hideHint();
    notify({ tone: 'ok', title: `Segment · ${label} ${(start / Math.max(1, globals.fps)).toFixed(2)}–${(end / Math.max(1, globals.fps)).toFixed(2)} s` });
}
/** Whether an event or a segment starts on another frame than the one shown. */
export const canJumpTimeline = () => Boolean(store?.loaded && [...store.events, ...store.segments].some((item) => item.frame !== currentFrameNumber()));
/** Jump to the previous (-1) or next (1) event or segment. */
export function jumpTimeline(direction) {
    if (!store?.loaded)
        return;
    const items = [...store.events, ...store.segments]
        .map((item) => ({ frame: item.frame, kind: item.kind, label: item.label }))
        .sort((a, b) => a.frame - b.frame);
    if (!items.length)
        return;
    const current = currentFrameNumber();
    const target = direction > 0
        ? items.find((item) => item.frame > current) ?? items[0]
        : [...items].reverse().find((item) => item.frame < current) ?? items[items.length - 1];
    if (!target)
        return;
    const index = frameIndexFor(target.frame);
    globals.actions.seek?.(index);
    showHint(`Jumped to ${target.kind} · ${target.label} at frame ${target.frame}`);
    window.setTimeout(() => { if (segmentStart === null)
        hideHint(); }, 1800);
    options?.redraw();
}
function showHint(text) {
    const hint = document.getElementById('timeline-hint');
    if (!hint)
        return;
    hint.textContent = text;
    hint.hidden = false;
}
function hideHint() {
    const hint = document.getElementById('timeline-hint');
    if (hint)
        hint.hidden = true;
}
async function deleteTimelineItem(kind, index) {
    if (!store?.loaded)
        return;
    if (!options?.writable)
        return;
    const items = kind === 'event' ? store.events : store.segments;
    const item = items[index];
    if (!item)
        return;
    const sure = await vfConfirm({
        title: `Delete this ${kind}?`,
        body: `${item.label} at frame ${item.frame}${kind === 'segment' && item.end_frame != null ? `–${item.end_frame}` : ''}`,
        confirm: `Delete ${kind}`,
        danger: true,
    });
    if (!sure)
        return;
    const next = items.filter((_, at) => at !== index);
    if (kind === 'event')
        store.events = next;
    else
        store.segments = next;
    selected = null;
    store.setTimeline(store.events, store.segments, 'timeline');
}
/** Delete the selected timeline item, if any (Delete key). */
export async function deleteSelectedTimelineItem() {
    if (!selected)
        return false;
    const { kind, index } = selected;
    await deleteTimelineItem(kind, index);
    return true;
}
// ---------------------------------------------------------- sidebar panels
function renderTimelineItemPanel() {
    const host = document.getElementById('timeline-item-panel');
    if (!host)
        return;
    if (!store?.loaded || !selected) {
        host.hidden = true;
        host.replaceChildren();
        itemForm = null;
        itemFormItem = null;
        itemIssueBox = null;
        return;
    }
    const items = selected.kind === 'event' ? store.events : store.segments;
    const item = items[selected.index];
    if (!item) {
        selected = null;
        host.hidden = true;
        host.replaceChildren();
        return;
    }
    const task = taskByKey(item.task);
    const classes = task?.classes.map((cls) => cls.name) ?? [item.label];
    const attrs = classAttributes(item.task, item.label);
    const writable = options?.writable !== false && store.writable;
    host.hidden = false;
    const labelSelect = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': 'Label' });
    for (const name of classes) {
        const option = h('option', { value: name }, name);
        option.selected = name === item.label;
        labelSelect.append(option);
    }
    labelSelect.disabled = !writable;
    labelSelect.addEventListener('change', () => {
        item.label = labelSelect.value;
        item.values = defaultValues(classAttributes(item.task, item.label));
        store?.setTimeline(store.events, store.segments, 'timeline');
    });
    const maxFrame = maxFrameNumber();
    const frameInput = h('input', {
        type: 'text', 'data-stepper': 'sm', inputmode: 'numeric', min: '0', max: String(maxFrame), step: '1',
        value: String(item.frame), 'aria-label': selected.kind === 'event' ? 'Frame' : 'Start frame', disabled: !writable,
    });
    let endInput = null;
    if (selected.kind === 'segment') {
        endInput = h('input', {
            type: 'text', 'data-stepper': 'sm', inputmode: 'numeric', min: String(item.frame + 1),
            max: String(maxFrame + 1), step: '1', value: String(item.end_frame ?? item.frame + 1),
            'aria-label': 'End frame', disabled: !writable,
        });
        endInput.addEventListener('change', () => {
            if (!endInput || endInput.value.trim() === '')
                return;
            const value = Math.round(Number(endInput.value));
            if (!Number.isFinite(value))
                return;
            item.end_frame = Math.max(item.frame + 1, Math.min(maxFrame + 1, value));
            endInput.value = String(item.end_frame);
            store?.setTimeline(store.events, store.segments, 'timeline');
        });
    }
    frameInput.addEventListener('change', () => {
        if (frameInput.value.trim() === '')
            return;
        const value = Math.round(Number(frameInput.value));
        if (!Number.isFinite(value))
            return;
        item.frame = Math.max(0, Math.min(maxFrame, value));
        frameInput.value = String(item.frame);
        if (selected.kind === 'segment' && item.end_frame != null && item.end_frame <= item.frame) {
            item.end_frame = Math.min(maxFrame + 1, item.frame + 1);
        }
        store?.setTimeline(store.events, store.segments, 'timeline');
    });
    let form = null;
    if (attrs.length) {
        form = renderAttributeForm(attrs, item.values ?? {}, {
            disabled: !writable,
            idPrefix: `tli-${selected.kind}-${selected.index}`,
            onChange: (key, value) => {
                if (!item.values)
                    item.values = {};
                if (value === undefined)
                    delete item.values[key];
                else
                    item.values[key] = value;
                store?.setTimeline(store.events, store.segments, 'timeline-edit');
            },
        });
        applyTimelineIssues(form, item);
    }
    itemForm = form;
    itemFormItem = item;
    itemIssueBox = h('div', { class: 'ma-field-issues', role: 'status' });
    const issueBox = itemIssueBox;
    renderTimelineItemIssueBox(item);
    const deleteBtn = h('button', {
        type: 'button', class: 'vf-btn vf-btn--sm vf-btn--danger', disabled: !writable,
        onclick: () => { if (selected)
            void deleteTimelineItem(selected.kind, selected.index); },
    }, h('i', { class: 'fas fa-trash', 'aria-hidden': 'true' }), 'Delete');
    const closeBtn = h('button', {
        type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', 'aria-label': 'Close the timeline item editor',
        onclick: () => clearTimelineSelection(),
    }, h('i', { class: 'fas fa-xmark', 'aria-hidden': 'true' }));
    host.replaceChildren(h('div', { class: 'vv-fields__head' }, h('h2', { class: 'vv-heading' }, h('i', { class: `fas ${selected.kind === 'event' ? 'fa-flag' : 'fa-ruler-horizontal'}`, 'aria-hidden': 'true' }), ` ${selected.kind === 'event' ? 'Event' : 'Segment'} · ${task?.name ?? item.task}`), closeBtn), h('div', { class: 'vv-field' }, h('span', { class: 'vv-field-label' }, 'Label'), labelSelect), h('div', { class: 'vv-field-row' }, h('div', { class: 'vv-field' }, h('span', { class: 'vv-field-label' }, selected.kind === 'event' ? 'Frame' : 'Start frame'), frameInput), endInput ? h('div', { class: 'vv-field' }, h('span', { class: 'vv-field-label' }, 'End frame'), endInput) : null), h('div', { class: 'vv-timeline-item__attrs' }, form ? form.element : h('p', { class: 'vv-muted' }, 'No attributes for this label.')), issueBox, h('div', { class: 'vv-timeline-item__actions' }, deleteBtn));
    enhanceSelect(labelSelect);
    enhanceStepper(frameInput);
    if (endInput)
        enhanceStepper(endInput);
}
function renderTimelineItemIssueBox(item) {
    if (!itemIssueBox || !store)
        return;
    const generic = store.issues.filter((issue) => issue.task === item.task && issue.label === item.label && !issue.field);
    itemIssueBox.replaceChildren(...generic.map((issue) => h('p', { class: `vf-flash vf-flash-${issue.severity === 'blocking' ? 'error' : 'note'}` }, issue.message)));
}
function applyTimelineIssues(form, item) {
    if (!form || !store)
        return;
    const issues = store.issues.filter((issue) => issue.task === item.task && issue.label === item.label);
    for (const defn of classAttributes(item.task, item.label)) {
        const matching = issues.filter((issue) => issue.field === defn.key);
        const blocking = matching.find((issue) => issue.severity === 'blocking');
        const warning = matching.find((issue) => issue.severity === 'warning');
        form.setError(defn.key, blocking ? blocking.message : warning?.message ?? null);
    }
}
function refreshTimelineItemErrors() {
    if (itemFormItem && itemForm)
        applyTimelineIssues(itemForm, itemFormItem);
    if (itemFormItem)
        renderTimelineItemIssueBox(itemFormItem);
}
function renderVideoFields() {
    const host = document.getElementById('video-fields');
    if (!host || !store)
        return;
    const built = buildFieldGroups(store, {
        origin: 'field', disabled: !store.writable, prefix: 'vifld',
    });
    fieldRefs = built.refs;
    host.replaceChildren(built.element);
}
function renderVideoColumns() {
    const host = document.getElementById('video-columns');
    if (!host || !store)
        return;
    const built = renderColumnsSection(store, {
        disabled: !store.writable, prefix: 'vicol', origin: 'column',
    });
    columnRefs = built.refs;
    host.replaceChildren(built.element);
}
function renderVideoMeta() {
    const host = document.getElementById('video-meta');
    if (!host || !store)
        return;
    host.replaceChildren(metadataChips(store.meta));
}
function applyVideoIssues() {
    if (!store)
        return;
    for (const { row, widget, warning, defn } of fieldRefs.values()) {
        const issues = store.fieldIssues(defn.key);
        const blocking = issues.find((issue) => issue.severity === 'blocking');
        const warn = issues.find((issue) => issue.severity === 'warning');
        widget.setError(blocking ? blocking.message : null);
        warning.textContent = warn && !blocking ? warn.message : '';
        warning.hidden = !warn || Boolean(blocking);
        row.classList.toggle('is-missing', Boolean(blocking));
        row.classList.toggle('is-warning', Boolean(warn) && !blocking);
    }
    applyColumnIssues(store, columnRefs);
    updateValidationChip(store);
}
function updateVideoVisibility() {
    if (!store)
        return;
    const values = store.effective();
    for (const { row, defn } of fieldRefs.values())
        row.hidden = !showIfMatches(defn, values);
}
function renderAllVideo() {
    if (!store)
        return;
    const panel = document.getElementById('video-fields-panel');
    const has = store.hasFields || timelineTasks().length > 0;
    if (panel)
        panel.hidden = !has;
    renderVideoColumns();
    renderVideoFields();
    renderVideoMeta();
    applyVideoIssues();
    renderTimelineItemPanel();
}
export function refreshVideoTimelinePanels() {
    if (!store?.loaded)
        return;
    renderAllVideo();
}
/** Validate the item response; show and focus the first blocking issue and return false when blocked. */
export async function validateVideoResponse() {
    if (!store?.loaded || !store.itemId)
        return true;
    if (!store.hasFields && !timelineTasks().length)
        return true;
    const issues = await store.validateNow();
    applyVideoIssues();
    renderTimelineItemPanel();
    const blocking = issues.filter((issue) => issue.severity === 'blocking');
    if (!blocking.length)
        return true;
    const first = blocking[0];
    openIssue(first);
    notify({ tone: 'error', title: 'Fix the fields before saving', body: first.message });
    return false;
}
function openIssue(issue) {
    if (!store)
        return;
    if (issue.task && issue.label) {
        const kind = timelineTasks().find((task) => task.key === issue.task)?.type;
        if (kind === 'event' || kind === 'segment') {
            const list = kind === 'segment' ? store.segments : store.events;
            const index = list.findIndex((item) => item.task === issue.task && item.label === issue.label);
            if (index >= 0) {
                selected = { kind, index };
                renderTimelineItemPanel();
                options?.redraw();
                return;
            }
        }
    }
    const field = issue.field ? fieldRefs.get(issue.field) : undefined;
    if (field) {
        field.row.scrollIntoView({ block: 'nearest' });
        field.widget.focus();
    }
}
/** Save the item response for real (no draft leniency); false when the server refused it. */
export async function saveVideoResponse() {
    if (!store?.loaded || !store.itemId)
        return true;
    if (!store.hasFields && !timelineTasks().length)
        return true;
    try {
        await store.save({ draft: false });
        return true;
    }
    catch (error) {
        if (error instanceof ApiError && error.status === 400) {
            applyVideoIssues();
            const issue = store.blockingIssues()[0];
            if (issue)
                openIssue(issue);
            notify({ tone: 'error', title: 'The fields could not be saved', body: error.message });
        }
        else {
            notifyError('Could not save the fields', error);
        }
        return false;
    }
}
export function initTimelineItems(config) {
    options = config;
    store = new ItemResponseStore({ project: config.project, kind: 'video' });
    store.subscribe((origin) => {
        if (!store)
            return;
        if (origin === 'saving')
            return;
        if (origin === 'load') {
            selected = null;
            renderAllVideo();
            config.redraw();
            return;
        }
        if (origin === 'validation' || origin === 'issues') {
            applyVideoIssues();
            refreshTimelineItemErrors();
            return;
        }
        if (origin === 'timeline-edit') {
            updateValidationChip(store);
            config.redraw();
            return;
        }
        if (origin === 'timeline') {
            renderTimelineItemPanel();
            updateValidationChip(store);
            config.redraw();
            return;
        }
        if (origin === 'saved') {
            updateValidationChip(store);
            config.redraw();
            return;
        }
        if (origin !== 'column')
            renderVideoColumns();
        if (origin !== 'field')
            renderVideoFields();
        updateVideoVisibility();
        applyVideoIssues();
    });
    document.querySelectorAll('[data-validation-chip]').forEach((chip) => {
        chip.addEventListener('click', () => {
            if (!store)
                return;
            const issue = store.blockingIssues()[0] ?? store.warningIssues()[0];
            if (issue)
                openIssue(issue);
        });
    });
}
/** Load the fields and timeline items of the video open in the editor. */
export async function loadVideoTimeline(videoId, writable) {
    if (!store)
        return;
    try {
        await store.ensureSchema();
        await store.load(videoId, 0, { writable });
        refreshVideoTimelinePanels();
        updateValidationChip(store);
    }
    catch (error) {
        notifyError('Could not load the video fields', error);
    }
}
export async function flushVideoTimeline() {
    if (store?.pendingEdit)
        await store.flush();
}
/** Fields of the selected timeline item's label class and the item fields, for tests. */
export function videoFieldsState() {
    return {
        fields: store?.fields.map((defn) => defn.key) ?? [],
        events: store?.events.length ?? 0,
        segments: store?.segments.length ?? 0,
        selected,
        itemFields: store?.fields ?? [],
    };
}
//# sourceMappingURL=timelineItems.js.map