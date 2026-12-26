/** An evaluation in tables: each task's measures, per class and per image, against a baseline where there is one. */
import { h, plural } from '../core/dom.js';
import type { ClassMetrics, ConfusionMatrix, TaskEvaluation } from '../core/types.js';
import { itemsTable } from './evaluationItems.js';

function metric(value: number | null | undefined, digits = 3): string {
    return value === null || value === undefined ? '–' : value.toFixed(digits);
}

function delta(primary: number | null, baseline: number | null): string {
    if (primary === null || baseline === null) return '';
    const change = primary - baseline;
    if (Math.abs(change) < 0.0005) return '0.000';
    return `${change > 0 ? '+' : ''}${change.toFixed(3)}`;
}

function summaryTable(task: TaskEvaluation, baseline: TaskEvaluation | null): HTMLElement {
    const rows: Array<[string, number | null, number | null, number]> = [
        ['Precision', task.precision, baseline?.precision ?? null, 3],
        ['Recall', task.recall, baseline?.recall ?? null, 3],
        ['F1', task.f1, baseline?.f1 ?? null, 3],
        ['mAP@.5', task.map50, baseline?.map50 ?? null, 3],
        ['mAP@.5:.95', task.map50_95, baseline?.map50_95 ?? null, 3],
    ];
    if (task.accuracy !== null) rows.push(['Accuracy', task.accuracy, baseline?.accuracy ?? null, 3]);
    rows.push(
        ['Ground truth', task.ground_truth, baseline?.ground_truth ?? null, 0],
        ['Suggestions', task.predictions, baseline?.predictions ?? null, 0],
        ['Matched', task.matched, baseline?.matched ?? null, 0],
    );
    if (task.ocr) {
        rows.push(
            ['OCR detection F1', task.ocr.detection_f1, baseline?.ocr?.detection_f1 ?? null, 3],
            ['CER', task.ocr.cer, baseline?.ocr?.cer ?? null, 3],
            ['WER', task.ocr.wer, baseline?.ocr?.wer ?? null, 3],
        );
    }
    const head = h('tr', {},
        h('th', { scope: 'col' }, 'Metric'),
        h('th', { scope: 'col' }, 'Run'),
        baseline ? h('th', { scope: 'col' }, 'Baseline') : null,
        baseline ? h('th', { scope: 'col' }, 'Delta') : null);
    const body = rows.map(([label, primary, other, digits]) => h('tr', {},
        h('th', { scope: 'row' }, label),
        h('td', {}, metric(primary, digits)),
        baseline ? h('td', {}, metric(other, digits)) : null,
        baseline ? h('td', {}, delta(primary, other)) : null));
    return h('div', { class: 'vf-table-wrap eval-summary' },
        h('table', { class: 'vf-table' }, h('thead', {}, head), h('tbody', {}, ...body)));
}

/** A table in a box of its own: it scrolls sideways there, with the keyboard too. */
function scroller(label: string, name: string, table: HTMLTableElement): HTMLElement {
    return h('div', { class: `vf-table-wrap ${name}`, role: 'region', tabindex: '0', 'aria-label': label }, table);
}

function classesTable(items: ClassMetrics[], baseline: ClassMetrics[] | null): HTMLElement {
    const baseByLabel = new Map((baseline ?? []).map((item) => [item.label, item]));
    const heads = ['Class', 'GT', 'Pred', 'TP', 'FP', 'FN', 'Precision', 'Recall', 'F1', 'AP',
        ...(baseline ? ['Base P', 'Base R', 'Base F1', 'Base AP'] : [])];
    const measures = (item?: ClassMetrics): string[] => [item?.precision, item?.recall, item?.f1, item?.ap].map((value) => metric(value));
    const rows = items.map((item) => h('tr', { 'data-class': item.label },
        h('th', { scope: 'row' }, item.label),
        ...[item.ground_truth, item.predictions, item.tp, item.fp, item.fn].map((count) => h('td', {}, String(count))),
        ...measures(item).map((text) => h('td', {}, text)),
        ...(baseline ? measures(baseByLabel.get(item.label)).map((text) => h('td', {}, text)) : [])));
    return scroller('Per class', 'eval-classes', h('table', { class: 'vf-table' },
        h('thead', {}, h('tr', {}, ...heads.map((text) => h('th', { scope: 'col' }, text)))), h('tbody', {}, ...rows)));
}

function confusionTable(confusion: ConfusionMatrix, title: string): HTMLElement {
    const head = h('tr', {}, h('th', { scope: 'col' }, 'Truth \\ Pred'),
        ...confusion.labels.map((label) => h('th', { scope: 'col' }, label)));
    const rows = confusion.labels.map((rowLabel, row) => h('tr', {},
        h('th', { scope: 'row' }, rowLabel),
        ...confusion.matrix[row].map((value, col) => h('td', {
            class: row === col && value > 0 ? 'is-agree' : (value > 0 ? 'is-error' : ''),
        }, value ? String(value) : '·'))));
    return h('div', { class: 'eval-matrix' },
        h('h4', {}, title),
        scroller(title, '',
            h('table', { class: 'vf-table eval-confusion' }, h('thead', {}, head), h('tbody', {}, ...rows))));
}

function ocrLanguagesTable(task: TaskEvaluation): HTMLElement | null {
    if (!task.ocr || !task.ocr.languages.length) return null;
    const rows = task.ocr.languages.map((language) => h('tr', {},
        h('th', { scope: 'row' }, language.language),
        h('td', {}, String(language.ground_truth)),
        h('td', {}, String(language.matched)),
        h('td', {}, metric(language.accuracy)),
        h('td', {}, metric(language.char_accuracy)),
        h('td', {}, metric(language.word_accuracy)),
        h('td', {}, metric(language.wer)),
        h('td', {}, metric(language.cer))));
    return h('div', { class: 'eval-ocr' },
        h('h4', {}, 'OCR by language'),
        scroller('OCR by language', '', h('table', { class: 'vf-table' },
            h('thead', {}, h('tr', {},
                h('th', { scope: 'col' }, 'Language'), h('th', { scope: 'col' }, 'GT'),
                h('th', { scope: 'col' }, 'Matched'), h('th', { scope: 'col' }, 'Accuracy'),
                h('th', { scope: 'col' }, 'Char accuracy'), h('th', { scope: 'col' }, 'Word accuracy'),
                h('th', { scope: 'col' }, 'WER'), h('th', { scope: 'col' }, 'CER'))),
            h('tbody', {}, ...rows))));
}

/** What cannot be told from the figures: whether the run went over the images it says nothing about. */
function unseenNote({ type, without_predictions: count }: TaskEvaluation, run: string): HTMLElement | null {
    if (!count) return null;
    const items = type === 'event' || type === 'segment' ? 'videos' : 'images';
    return h('p', { class: 'vf-muted eval-unseen' },
        `${count.toLocaleString()} of these ${items} ${count === 1 ? 'has' : 'have'} no suggestion from ${run}. `
        + `If the run did not go over ${count === 1 ? 'it, its' : 'them, their'} objects still count as missed: compare on ${items} it saw.`);
}

export function renderTask(task: TaskEvaluation, baseline: TaskEvaluation | null): HTMLElement {
    const matrices = baseline
        ? h('div', { class: 'eval-matrices' },
            confusionTable(task.confusion, 'Confusion matrix'),
            confusionTable(baseline.confusion, 'Baseline confusion matrix'))
        : confusionTable(task.confusion, 'Confusion matrix');
    return h('section', { class: 'eval-task', 'data-task': task.task },
        h('div', { class: 'eval-task__head' },
            h('h3', {}, `${task.task} · ${task.type}`),
            h('span', { class: 'eval-badge' }, task.metric),
            h('span', { class: 'vf-muted' }, `IoU ${task.iou_threshold} · confidence ≥ ${task.confidence_threshold}`)),
        task.unannotated ? h('p', { class: 'vf-muted eval-unannotated' },
            `${plural(task.unannotated, 'image')} with suggestions left out: not annotated or approved yet.`) : null,
        unseenNote(task, 'this run'),
        baseline && unseenNote(baseline, 'the baseline run'),
        summaryTable(task, baseline),
        h('h4', {}, 'Per class'),
        classesTable(task.classes, baseline?.classes ?? null),
        ocrLanguagesTable(task),
        matrices,
        h('h4', {}, 'Per image'),
        h('p', { class: 'vf-muted eval-items-note' }, 'Click a column heading to sort by FP or FN.'),
        scroller('Per image', 'eval-items', itemsTable(task.items, baseline?.items ?? null)));
}
