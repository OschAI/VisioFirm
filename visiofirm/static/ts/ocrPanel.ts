import { api } from './api.js';
import { drawImage } from './annotationDrawing.js';
import { pushToUndoStack } from './annotationCore.js';
import { h, queryAll, requireId } from './dom.js';
import { noteEdit } from './editorSaves.js';
import {
    activeTask, activeType, annotations, currentEditKey, currentImageKey, ownTask, projectName, readOnly,
    selectedAnnotation, setSelectedAnnotation, onAnnotationsChange, onSelectionChange,
} from './globals.js';
import { confidenceOf, sortedLines, textMetaOf } from './ocrOrder.js';
import type { Annotation, Granularity, OcrRegionIn, TextMeta } from './types.js';
import { notify, notifyError } from './ui/tray.js';

/**
 * The OCR text panel: the image's text regions in reading order, each with an
 * inline editor, its confidence, a low-confidence filter and "Accept >= 0.90".
 *
 * Enter moves to the next line, Alt+Up/Down reorders, and the reading-order
 * tool on the canvas assigns numbers by clicking regions in sequence.
 */

const LOW_CONFIDENCE = 0.8;
const ACCEPT_CONFIDENCE = 0.9;
const UNITS: Granularity[] = ['word', 'line', 'block'];
const LANGUAGE_RE = /^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$/;

let unit: Granularity = 'line';
let lowOnly = false;
/** The last task the panel rendered for, so its default unit follows a task switch. */
let lastTaskKey: string | null = null;
/** Regions clicked so far with the reading-order tool, on the current image. */
let orderRun: Annotation[] = [];
let orderRunImage: string | null = null;
/** Each rendered row's annotation, for selection highlighting without a rebuild. */
const rows = new Map<HTMLElement, Annotation>();
let list: HTMLElement | null = null;
let summary: HTMLElement | null = null;
let acceptButton: HTMLButtonElement | null = null;
let lowCheck: HTMLInputElement | null = null;
let detail: HTMLElement | null = null;

function defaultUnit(): Granularity {
    const configured = activeTask?.config?.granularity;
    return typeof configured === 'string' && (UNITS as string[]).includes(configured)
        ? configured as Granularity
        : 'line';
}

function isOcrTask(): boolean {
    return activeType.key === 'text_region';
}

/** The active task's text regions, in reading order. */
export function textLines(): Annotation[] {
    if (!isOcrTask()) return [];
    return sortedLines(annotations.filter((a) => ownTask(a) && (a.type === 'rect' || a.type === 'obbox' || a.type === 'polygon')));
}

function visibleLines(): Annotation[] {
    const all = textLines();
    if (!lowOnly) return all;
    return all.filter((a) => {
        const confidence = confidenceOf(a);
        return confidence !== null && confidence < LOW_CONFIDENCE;
    });
}

function showTextPane(): void {
    const panel = requireId('side-panel');
    const pane = document.getElementById('pane-text');
    if (!pane) return;
    queryAll<HTMLElement>('.ma-pane', panel).forEach((item) => { item.hidden = item !== pane; });
    queryAll<HTMLElement>('.ma-rail-btn[data-pane]', panel).forEach((button) => {
        button.classList.toggle('is-active', button.dataset.pane === 'text');
    });
    panel.classList.remove('is-folded');
}

export function showOcrPane(): void {
    if (isOcrTask() && document.getElementById('pane-text')) showTextPane();
}

/** Change one metadata field of the selected line. */
function applyMeta(field: 'language' | 'script' | 'legibility', value: string): void {
    const target = selectedAnnotation;
    if (!target || !textLines().includes(target)) return;
    const meta = textMetaOf(target);
    if (meta[field] === value || !pushToUndoStack()) return;
    if (field === 'language') target.textMeta = { ...meta, language: value };
    else if (field === 'script') target.textMeta = { ...meta, script: value as TextMeta['script'] };
    else target.textMeta = { ...meta, legibility: value as TextMeta['legibility'] };
    drawImage();
    refreshOcrPanel();
}

/** The selected line's language, script and legibility below the list. */
function renderDetail(): void {
    if (!detail) return;
    const all = textLines();
    const target = selectedAnnotation && all.includes(selectedAnnotation) ? selectedAnnotation : null;
    detail.hidden = target === null;
    if (target === null) {
        detail.replaceChildren();
        return;
    }
    const meta = textMetaOf(target);
    const number = all.indexOf(target) + 1;
    const language = h('input', {
        type: 'text', class: 'vf-input ocr-lang', value: meta.language, maxlength: '35',
        'aria-label': 'Language', autocomplete: 'off', spellcheck: 'false', readonly: readOnly,
    });
    language.addEventListener('change', () => {
        const value = language.value.trim();
        if (value === meta.language) return;
        if (!LANGUAGE_RE.test(value)) {
            language.value = meta.language;
            notify({ tone: 'warn', title: 'Language must be a BCP-47 code such as en or fr-FR' });
            return;
        }
        applyMeta('language', value);
    });
    const segmented = (
        label: string, field: 'script' | 'legibility', current: string, choices: Array<[string, string]>,
    ): HTMLElement => h('div', { class: 'ocr-detail__row' },
        h('span', { class: 'ocr-detail__label' }, label),
        h('div', { class: 'vb-segmented ocr-seg', role: 'group', 'aria-label': label },
            ...choices.map(([value, text]) => h('button', {
                type: 'button', class: value === current ? 'is-active' : '',
                'aria-pressed': String(value === current), disabled: readOnly,
                onclick: () => applyMeta(field, value),
            }, text))));
    detail.replaceChildren(
        h('h3', { class: 'ocr-detail__title', id: 'ocr-detail-title' }, `Selected line · ${number}`),
        h('div', { class: 'ocr-detail__row' },
            h('span', { class: 'ocr-detail__label' }, 'Language'), language),
        segmented('Script', 'script', meta.script, [['printed', 'Printed'], ['handwritten', 'Handwritten']]),
        segmented('Legibility', 'legibility', meta.legibility, [
            ['legible', 'Legible'], ['partly', 'Partly'], ['illegible', 'Illegible'],
        ]));
}

/** Re-announce the selection without rebuilding the list (keeps the typed text). */
function refreshSelection(): void {
    for (const [row, annotation] of rows) {
        row.classList.toggle('is-selected', annotation === selectedAnnotation);
    }
    if (selectedAnnotation) {
        for (const [row, annotation] of rows) {
            if (annotation === selectedAnnotation) row.scrollIntoView({ block: 'nearest' });
        }
    }
    renderDetail();
}

function selectLine(annotation: Annotation): void {
    if (selectedAnnotation !== annotation) {
        setSelectedAnnotation(annotation);
        drawImage();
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

function rowOf(annotation: Annotation, number: number): HTMLElement {
    const meta = textMetaOf(annotation);
    const confidence = confidenceOf(annotation);
    const input = h('input', {
        type: 'text', class: 'vf-input ocr-input', value: annotation.text ?? '',
        'aria-label': `Text of line ${number}`, spellcheck: 'false', autocomplete: 'off', readonly: readOnly,
    });
    let pushed = false;
    input.addEventListener('focus', () => { pushed = false; selectLine(annotation); });
    input.addEventListener('input', () => {
        pushed ||= pushToUndoStack();
        if (!pushed) return;
        annotation.text = input.value;
    });
    input.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') {
            event.preventDefault();
            moveFocus(annotation, event.shiftKey ? -1 : 1);
        } else if (!readOnly && event.altKey && (event.key === 'ArrowUp' || event.key === 'ArrowDown') && !event.ctrlKey && !event.metaKey) {
            event.preventDefault();
            event.stopPropagation();
            reorderLine(annotation, event.key === 'ArrowUp' ? -1 : 1);
            focusInput(annotation);
        } else if (event.key === 'Escape') {
            input.blur();
        }
    });
    const metaLine = h('div', { class: 'ocr-line__meta' },
        h('span', { class: 'ocr-label' }, annotation.label || 'text'),
        h('span', {}, meta.language),
        h('span', {}, meta.script),
        meta.legibility !== 'legible' ? h('span', { class: 'ocr-warn' }, meta.legibility) : null);

    const accepted = !annotation.isPreannotation;
    const low = !accepted && confidence !== null && confidence < LOW_CONFIDENCE;
    const confidenceCell = h('span', { class: `ocr-conf${low ? ' ocr-conf--low' : ''}` },
        accepted
            ? h('i', { class: 'fas fa-check ocr-ok', 'aria-hidden': 'true' })
            : (confidence !== null ? confidence.toFixed(2) : '–'));
    const row = h('li', {
        class: `ocr-line${accepted ? '' : ' is-proposal'}${low ? ' is-low' : ''}`,
        'data-line': String(number),
    },
        h('button', {
            type: 'button', class: 'ocr-num', 'aria-label': `Select line ${number}`,
            onclick: () => { selectLine(annotation); drawImage(); },
        }, String(number)),
        h('div', { class: 'ocr-line__body' }, input, metaLine),
        confidenceCell);
    row.addEventListener('click', (event) => {
        if (event.target !== input) selectLine(annotation);
    });
    rows.set(row, annotation);
    return row;
}

function renderUnit(): void {
    const group = document.getElementById('ocr-unit');
    if (!group) return;
    for (const button of queryAll<HTMLButtonElement>('button[data-unit]', group)) {
        const on = button.dataset.unit === unit;
        button.classList.toggle('is-active', on);
        button.setAttribute('aria-pressed', String(on));
        button.disabled = readOnly;
    }
}

/** Show the image's text lines; called on load, selection, edits and task switches. */
export function refreshOcrPanel(): void {
    const pane = document.getElementById('pane-text');
    if (!pane || !list || !summary) return;
    if (activeTask && activeTask.key !== lastTaskKey) {
        lastTaskKey = activeTask.key;
        unit = defaultUnit();
        orderRun = [];
        if (isOcrTask()) showTextPane();
    }
    rows.clear();
    renderUnit();
    if (lowCheck) lowCheck.checked = lowOnly;

    if (!isOcrTask()) {
        summary.textContent = '';
        list.replaceChildren(h('li', { class: 'ocr-empty' }, 'Switch to the text task to list its lines.'));
        if (acceptButton) acceptButton.disabled = true;
        const badge = document.getElementById('text-badge');
        if (badge) badge.hidden = true;
        const rail = document.querySelector<HTMLElement>('.ma-rail-btn[data-pane="text"]');
        if (rail) rail.setAttribute('aria-label', 'Text lines');
        if (detail) {
            detail.hidden = true;
            detail.replaceChildren();
        }
        return;
    }

    const all = textLines();
    const accepted = all.filter((a) => !a.isPreannotation).length;
    const toCheck = all.length - accepted;
    summary.textContent = `${all.length} lines · ${accepted} accepted · ${toCheck} to check`;
    const badge = document.getElementById('text-badge');
    if (badge) {
        badge.hidden = toCheck === 0;
        badge.textContent = String(toCheck);
    }
    // The badge's number is visible text, so the button's name includes it.
    const rail = document.querySelector<HTMLElement>('.ma-rail-btn[data-pane="text"]');
    if (rail) rail.setAttribute('aria-label', toCheck === 0 ? 'Text lines' : `Text lines, ${toCheck} to check`);
    const shown = visibleLines();
    const items = shown.map((annotation, index) => {
        const number = all.indexOf(annotation) + 1;
        return rowOf(annotation, Number.isInteger(number) && number > 0 ? number : index + 1);
    });
    if (!items.length) {
        list.replaceChildren(h('li', { class: 'ocr-empty' },
            lowOnly ? 'No line is below 0.80.' : 'No text lines yet. Draw a text box, or pre-annotate.'));
    } else {
        list.replaceChildren(...items);
    }
    if (acceptButton) {
        acceptButton.disabled = readOnly
            || !all.some((a) => a.isPreannotation && (confidenceOf(a) ?? 0) >= ACCEPT_CONFIDENCE);
    }
    refreshSelection();
}

/** Accept every model proposal at or above 0.90 as the annotator's own. */
function acceptHigh(): void {
    const candidates = textLines().filter(
        (a) => a.isPreannotation && (confidenceOf(a) ?? 0) >= ACCEPT_CONFIDENCE,
    );
    if (!candidates.length || !pushToUndoStack()) return;
    const confidences = new Map<Annotation, number | null>();
    for (const annotation of candidates) confidences.set(annotation, confidenceOf(annotation));
    for (const annotation of candidates) {
        annotation.isPreannotation = false;
        delete annotation.confidence;
        annotation.textMeta = { ...textMetaOf(annotation), confidence: confidences.get(annotation) ?? null };
    }
    drawImage();
    refreshOcrPanel();
}

/** Reading-order tool: click regions in sequence; clicked ones come first, in that order. */
export function orderAnnotation(annotation: Annotation): void {
    const all = textLines();
    if (!all.includes(annotation)) return;
    if (orderRunImage !== currentImageKey) {
        orderRun = [];
        orderRunImage = currentImageKey;
    }
    if (orderRun.length >= all.length) orderRun = [];
    if (orderRun.includes(annotation) || !pushToUndoStack()) return;
    orderRun.push(annotation);
    const remaining = sortedLines(all).filter((item) => !orderRun.includes(item));
    [...orderRun, ...remaining].forEach((item, index) => { item.readingOrder = index + 1; });
    setSelectedAnnotation(annotation);
    drawImage();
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
    setSelectedAnnotation(annotation);
    drawImage();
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
    isOcrTask() && selectedAnnotation !== null && lineBeside(selectedAnnotation, delta) !== undefined;

/** Alt+Up/Down on the canvas: reorder the selected line. */
export function reorderSelected(delta: number): boolean {
    if (!isOcrTask() || !selectedAnnotation) return false;
    return reorderLine(selectedAnnotation, delta);
}

/** Draw a box or polygon and fill its transcription at once with the OCR model. */
export async function readRegionFor(annotation: Annotation): Promise<void> {
    const key = currentImageKey;
    if (!key || readOnly) return;
    const filename = decodeURIComponent(key.split('/').pop() ?? key);
    const region: OcrRegionIn = annotation.points?.length
        ? { polygon: annotation.points.flatMap((point) => [point.x, point.y]), rotation: annotation.rotation || 0 }
        : {
            bbox: [annotation.x ?? 0, annotation.y ?? 0, annotation.width ?? 0, annotation.height ?? 0],
            rotation: annotation.rotation || 0,
        };
    if (annotation.readingOrder === undefined || annotation.readingOrder === null) {
        const others = textLines().filter((item) => item !== annotation);
        annotation.readingOrder = others.reduce((max, item) => Math.max(max, item.readingOrder ?? 0), 0) + 1;
    }
    const before = annotation.text;
    try {
        const result = await api.images.ocr(projectName, filename, {
            region, granularity: unit, task: activeTask?.key ?? null,
        });
        // Gone from view, or typed by hand meanwhile.
        if (!annotations.includes(annotation) || currentImageKey !== key || annotation.text !== before) return;
        const texts = result.regions.map((item) => item.text).filter(Boolean);
        const confidences = result.regions
            .map((item) => item.confidence)
            .filter((value): value is number => value !== null);
        const confidence = confidences.length
            ? confidences.reduce((sum, value) => sum + value, 0) / confidences.length
            : null;
        const language = result.regions[0]?.text_meta.language ?? textMetaOf(annotation).language;
        annotation.text = texts.join(' ') || result.text.replace(/\s*\n\s*/g, ' ');
        annotation.textMeta = { ...textMetaOf(annotation), granularity: unit, language, confidence };
        // The box may have been saved before its text came. Undo takes both back together.
        noteEdit(currentEditKey);
        drawImage();
        refreshOcrPanel();
    } catch (error) {
        refreshOcrPanel();
        notifyError('Could not read the region', error, { retry: () => void readRegionFor(annotation) });
    }
}

function setUnit(next: Granularity): void {
    if (readOnly) return;
    unit = next;
    if (selectedAnnotation && textLines().includes(selectedAnnotation) && pushToUndoStack()) {
        selectedAnnotation.textMeta = { ...textMetaOf(selectedAnnotation), granularity: unit };
        drawImage();
    }
    refreshOcrPanel();
}

export function initOcrPanel(): void {
    const pane = document.getElementById('pane-text');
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
    list = requireId('ocr-list');
    summary = requireId('ocr-summary');
    acceptButton = requireId<HTMLButtonElement>('ocr-accept');
    lowCheck = requireId<HTMLInputElement>('ocr-low-only');
    detail = requireId('ocr-detail');
    lowCheck.addEventListener('change', () => {
        lowOnly = lowCheck!.checked;
        refreshOcrPanel();
    });
    onSelectionChange(() => refreshSelection());
    onAnnotationsChange(() => {
        orderRun = [];
        refreshOcrPanel();
    });
    document.getElementById('order-mode')?.addEventListener('click', () => {
        orderRun = [];
        orderRunImage = currentImageKey;
    });
    refreshOcrPanel();
    if (isOcrTask()) showTextPane();
}
