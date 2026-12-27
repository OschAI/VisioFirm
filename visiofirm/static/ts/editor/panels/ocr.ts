import { api } from '../../core/api.js';
import { adopt, pushToUndoStack } from '../annotations.js';
import { byId, h, plural, query, queryAll, requireId, setPicked } from '../../core/dom.js';
import { lineDetail } from './ocrDetail.js';
import { LOW_CONFIDENCE, lineRow, type LineActions } from './ocrRow.js';
import { showPane } from './side.js';
import { noteEdit } from '../shared/saves.js';
import { annotationsChanged, inView, onAnnotationsChange } from '../state/image.js';
import { filenameOf, projectName } from '../state/page.js';
import { onSelectionChange, select, selection } from '../state/selection.js';
import { ownTask, work } from '../state/task.js';
import { confidenceOf, sortedLines, textMetaOf } from '../ocrRegions.js';
import type { Annotation, Granularity, OcrRegionIn, OcrResult, TextMeta } from '../../core/types.js';
import { notify, notifyError } from '../../ui/tray.js';

/**
 * The OCR text panel: the image's text regions in reading order, each with an
 * inline editor, its confidence, a low-confidence filter and "Accept >= 0.90".
 *
 * Enter moves to the next line, Alt+Up/Down reorders, and the reading-order
 * tool on the canvas assigns numbers by clicking regions in sequence.
 */

const ACCEPT_CONFIDENCE = 0.9;
const UNITS: Granularity[] = ['word', 'line', 'block'];

let unit: Granularity = 'line';
let lowOnly = false;
/** The last task the panel rendered for, so its default unit follows a task switch. */
let lastTaskKey: string | null = null;
/** Regions clicked so far with the reading-order tool, on the current image. */
let orderRun: Annotation[] = [];
let orderRunImage: string | null = null;
/** Each rendered row's annotation, for selection highlighting without a rebuild. */
const rows = new Map<HTMLElement, Annotation>();
/** The parts of the panel that change; null on a page without a text task. */
let parts: {
    list: HTMLElement; summary: HTMLElement; accept: HTMLButtonElement; lowOnly: HTMLInputElement; detail: HTMLElement;
} | null = null;

/** What a line of the list asks for. */
const actions: LineActions = {
    select: selectLine,
    moveFocus,
    reorder: (line, delta) => {
        reorderLine(line, delta);
        focusInput(line);
    },
};

function defaultUnit(): Granularity {
    const configured = work.task.config?.granularity;
    return UNITS.find((one) => one === configured) ?? 'line';
}

function isOcrTask(): boolean {
    return work.type.key === 'text_region';
}

/** The active task's text regions, in reading order. */
export function textLines(): Annotation[] {
    if (!isOcrTask()) return [];
    return sortedLines(inView.annotations.filter((a) => ownTask(a) && (a.type === 'rect' || a.type === 'obbox' || a.type === 'polygon')));
}

function visibleLines(): Annotation[] {
    const all = textLines();
    if (!lowOnly) return all;
    return all.filter((a) => {
        const confidence = confidenceOf(a);
        return confidence !== null && confidence < LOW_CONFIDENCE;
    });
}

/** Turn to the text pane of a task that has one; a panel the person folded stays so. */
export function showOcrPane(): void {
    if (isOcrTask() && byId('pane-text')) showPane('text', false);
}

/** Change what is known of the selected line. */
function changeMeta(change: Partial<TextMeta>): void {
    const target = selection.annotation;
    if (!target || !textLines().includes(target)) return;
    const meta = textMetaOf(target);
    const next = { ...meta, ...change };
    if ((next.language === meta.language && next.script === meta.script && next.legibility === meta.legibility)
        || !pushToUndoStack()) return;
    target.textMeta = next;
    refreshOcrPanel();
}

/** The selected line's language, script and legibility below the list. */
function renderDetail(): void {
    if (!parts) return;
    const target = selection.annotation;
    const number = target ? textLines().indexOf(target) + 1 : 0;
    parts.detail.hidden = number === 0;
    parts.detail.replaceChildren(...(target && number ? lineDetail(target, number, changeMeta) : []));
}

/** Re-announce the selection without rebuilding the list (keeps the typed text). */
function refreshSelection(): void {
    for (const [row, annotation] of rows) {
        row.classList.toggle('is-selected', annotation === selection.annotation);
    }
    if (selection.annotation) {
        for (const [row, annotation] of rows) {
            if (annotation === selection.annotation) row.scrollIntoView({ block: 'nearest' });
        }
    }
    renderDetail();
}

function selectLine(annotation: Annotation): void {
    if (selection.annotation !== annotation) {
        select(annotation);
    }
}

function focusInput(annotation: Annotation): void {
    for (const [row, item] of rows) {
        const input = row.querySelector<HTMLInputElement>('.ocr-input');
        if (item === annotation && input) {
            input.focus();
            // Continue at the end of the line, ready to append or edit.
            input.setSelectionRange(input.value.length, input.value.length);
            return;
        }
    }
}

/** Move focus to the next (or previous) line as displayed. */
function moveFocus(annotation: Annotation, delta: number): void {
    const shown = visibleLines();
    const at = shown.indexOf(annotation);
    const next = shown[at + delta];
    if (next) focusInput(next);
}

function renderUnit(): void {
    const group = byId('ocr-unit');
    if (!group) return;
    for (const button of queryAll<HTMLButtonElement>('button[data-unit]', group)) {
        const on = button.dataset.unit === unit;
        setPicked(button, on);
        button.disabled = inView.readOnly;
    }
}

/** How many lines are left to check, on the pane's button; its name says what the badge shows. */
function showToCheck(count: number): void {
    const badge = byId('text-badge');
    if (badge) {
        badge.hidden = count === 0;
        badge.textContent = String(count);
    }
    query('.ma-rail-btn[data-pane="text"]')
        ?.setAttribute('aria-label', count === 0 ? 'Text lines' : `Text lines, ${count} to check`);
}

/** Show the image's text lines; called on load, selection, edits and task switches. */
export function refreshOcrPanel(): void {
    if (!parts) return;
    if (work.task.key !== lastTaskKey) {
        lastTaskKey = work.task.key;
        unit = defaultUnit();
        orderRun = [];
        showOcrPane();
    }
    rows.clear();
    renderUnit();
    parts.lowOnly.checked = lowOnly;
    const empty = (text: string): HTMLElement => h('li', { class: 'ocr-empty' }, text);
    if (!isOcrTask()) {
        parts.summary.textContent = '';
        parts.list.replaceChildren(empty('Switch to the text task to list its lines.'));
        parts.accept.disabled = true;
        showToCheck(0);
        parts.detail.hidden = true;
        parts.detail.replaceChildren();
        return;
    }
    const all = textLines();
    const accepted = all.filter((a) => !a.isPreannotation).length;
    parts.summary.textContent = `${plural(all.length, 'line')} · ${accepted} accepted · ${all.length - accepted} to check`;
    showToCheck(all.length - accepted);
    for (const annotation of visibleLines()) rows.set(lineRow(annotation, all.indexOf(annotation) + 1, actions), annotation);
    parts.list.replaceChildren(...(rows.size ? rows.keys()
        : [empty(lowOnly ? 'No line is below 0.80.' : 'No text lines yet. Draw a text box, or pre-annotate.')]));
    parts.accept.disabled = inView.readOnly
        || !all.some((a) => a.isPreannotation && (confidenceOf(a) ?? 0) >= ACCEPT_CONFIDENCE);
    refreshSelection();
}

/** Accept every model proposal at or above 0.90 as the annotator's own. */
function acceptHigh(): void {
    const candidates = textLines().filter(
        (a) => a.isPreannotation && (confidenceOf(a) ?? 0) >= ACCEPT_CONFIDENCE,
    );
    if (!candidates.length || !pushToUndoStack()) return;
    candidates.forEach(adopt);
    refreshOcrPanel();
}

/** Reading-order tool: click regions in sequence; clicked ones come first, in that order. */
export function orderAnnotation(annotation: Annotation): void {
    const all = textLines();
    if (!all.includes(annotation)) return;
    if (orderRunImage !== inView.url) {
        orderRun = [];
        orderRunImage = inView.url;
    }
    if (orderRun.length >= all.length) orderRun = [];
    if (orderRun.includes(annotation) || !pushToUndoStack()) return;
    orderRun.push(annotation);
    const remaining = sortedLines(all).filter((item) => !orderRun.includes(item));
    [...orderRun, ...remaining].forEach((item, index) => { item.readingOrder = index + 1; });
    select(annotation);
    refreshOcrPanel();
}

/** Move a line up or down in reading order by one place. */
export function reorderLine(annotation: Annotation, delta: number): boolean {
    if (!lineBeside(annotation, delta) || !pushToUndoStack()) return false;
    const ordered = sortedLines(textLines());
    const at = ordered.indexOf(annotation);
    const target = at + delta;
    orderRun = [];
    [ordered[at], ordered[target]] = [ordered[target], ordered[at]];
    ordered.forEach((item, index) => { item.readingOrder = index + 1; });
    select(annotation);
    refreshOcrPanel();
    return true;
}

/** The line `delta` places from this one in the reading order. */
function lineBeside(annotation: Annotation, delta: number): Annotation | undefined {
    const ordered = sortedLines(textLines());
    const at = ordered.indexOf(annotation);
    return at < 0 ? undefined : ordered[at + delta];
}

/** Whether the selected line has one to change places with. */
export const canReorderSelected = (delta: number): boolean =>
    isOcrTask() && selection.annotation !== null && lineBeside(selection.annotation, delta) !== undefined;

/** Alt+Up/Down on the canvas: reorder the selected line. */
export function reorderSelected(delta: number): boolean {
    if (!isOcrTask() || !selection.annotation) return false;
    return reorderLine(selection.annotation, delta);
}

/** The part of the picture a box or polygon covers, as the server reads it. */
function regionOf(annotation: Annotation): OcrRegionIn {
    const rotation = annotation.rotation || 0;
    return annotation.points?.length
        ? { polygon: annotation.points.flatMap((point) => [point.x, point.y]), rotation }
        : { bbox: [annotation.x ?? 0, annotation.y ?? 0, annotation.width ?? 0, annotation.height ?? 0], rotation };
}

/** Put what the model read in a region on it. */
function takeReading(annotation: Annotation, result: OcrResult): void {
    const confidences = result.regions.map((item) => item.confidence).filter((value): value is number => value !== null);
    const confidence = confidences.length ? confidences.reduce((sum, value) => sum + value, 0) / confidences.length : null;
    const meta = textMetaOf(annotation);
    annotation.text = result.regions.map((item) => item.text).filter(Boolean).join(' ') || result.text.replace(/\s*\n\s*/g, ' ');
    annotation.textMeta = { ...meta, granularity: unit, language: result.regions[0]?.text_meta.language ?? meta.language, confidence };
}

/** Fill the text of a box or polygon just drawn at once, with the OCR model. */
export async function readRegionFor(annotation: Annotation): Promise<void> {
    const key = inView.url;
    if (!key || inView.readOnly) return;
    annotation.readingOrder ??= Math.max(0, ...textLines().map((item) => item.readingOrder ?? 0)) + 1;
    refreshOcrPanel();  // its line is there to type in while the model reads
    const before = annotation.text;
    try {
        const result = await api.images.ocr(projectName, filenameOf(key), {
            region: regionOf(annotation), granularity: unit, task: work.task.key ?? null,
        });
        // Gone from view, or typed by hand meanwhile.
        if (!inView.annotations.includes(annotation) || inView.url !== key || annotation.text !== before) return;
        takeReading(annotation, result);
        // The box may have been saved before its text came. Undo takes both back together.
        noteEdit(inView.editKey);
        annotationsChanged();
        refreshOcrPanel();
    } catch (error) {
        notifyError('Could not read the region', error, { retry: () => {
            if (inView.url === key && inView.annotations.includes(annotation)) void readRegionFor(annotation);
            else notify({ tone: 'warn', title: 'That region is not in view any more', body: 'Type its text in its own image, or draw it there again.' });
        } });
    }
}

function setUnit(next: Granularity): void {
    if (inView.readOnly) return;
    unit = next;
    if (selection.annotation && textLines().includes(selection.annotation) && pushToUndoStack()) {
        selection.annotation.textMeta = { ...textMetaOf(selection.annotation), granularity: unit };
    }
    refreshOcrPanel();
}

export function initOcrPanel(): void {
    const pane = byId('pane-text');
    if (!pane) return;
    pane.replaceChildren(
        h('div', { class: 'ocr-head' },
            h('h2', { class: 'ocr-title' }, 'Text lines'),
            h('span', { class: 'ocr-summary', id: 'ocr-summary' })),
        h('div', { class: 'ocr-controls' },
            h('div', { class: 'ocr-unit' },
                h('span', { class: 'ocr-label' }, 'Unit'),
                h('div', { class: 'vb-segmented', id: 'ocr-unit', role: 'group', 'aria-label': 'Granularity' },
                    ...UNITS.map((value) => h('button', {
                        type: 'button', 'data-unit': value, onclick: () => setUnit(value),
                    }, value[0].toUpperCase() + value.slice(1))))),
            h('div', { class: 'ocr-row' },
                h('label', { class: 'ocr-filter' },
                    h('input', { type: 'checkbox', class: 'vf-check', id: 'ocr-low-only' }),
                    ' Show only confidence < 0.80'),
                h('button', {
                    type: 'button', class: 'vf-btn vf-btn--sm', id: 'ocr-accept', onclick: acceptHigh,
                }, 'Accept ≥ 0.90'))),
        h('ol', { class: 'ocr-list', id: 'ocr-list', 'aria-label': 'Text lines in reading order' }),
        h('div', { class: 'ocr-detail', id: 'ocr-detail', hidden: true }),
    );
    const low = requireId<HTMLInputElement>('ocr-low-only');
    parts = {
        list: requireId('ocr-list'), summary: requireId('ocr-summary'), accept: requireId<HTMLButtonElement>('ocr-accept'),
        lowOnly: low, detail: requireId('ocr-detail'),
    };
    low.addEventListener('change', () => {
        lowOnly = low.checked;
        refreshOcrPanel();
    });
    onSelectionChange(() => refreshSelection());
    onAnnotationsChange(() => {
        orderRun = [];
        refreshOcrPanel();
    });
    byId('order-mode')?.addEventListener('click', () => {
        orderRun = [];
        orderRunImage = inView.url;
    });
    refreshOcrPanel();
    showOcrPane();
}
