import { api } from './api.js';
import { errorText, h, plural, requireId } from './dom.js';
import { initSelects, refreshSelect } from './ui/select.js';
import { initSteppers } from './ui/stepper.js';
import { notifyError } from './ui/tray.js';
import type {
    ClassMetrics, ConfusionMatrix, EvaluationOut, ItemErrorCounts, PredictionRunOut, TaskEvaluation,
} from './types.js';

/**
 * The Runs & evaluation page: every prediction run, evaluating one against the
 * Final set (or two side by side), and the saved evaluations. Everything here
 * goes through the REST API, so scripts and the SDK get the same answers.
 */

const page = requireId('runs-page');
const projectName = page.dataset.project ?? '';
const writable = page.dataset.writable === 'true';

let runs: PredictionRunOut[] = [];

const runSelect = requireId<HTMLSelectElement>('runs-run');
const baselineSelect = requireId<HTMLSelectElement>('runs-baseline');
const evaluateButton = requireId<HTMLButtonElement>('runs-evaluate');
const feedback = requireId('evaluate-feedback');

function shortDate(iso: string): string {
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? iso : date.toLocaleString(undefined, {
        month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
    });
}

function runLabel(run: PredictionRunOut): string {
    const parts = [run.model || run.kind, run.kind];
    if (run.task) parts.push(run.task);
    parts.push(shortDate(run.created_at));
    return parts.join(' · ');
}

function runName(id: string): string {
    const run = runs.find((candidate) => candidate.id === id);
    return run ? `${run.model || run.kind} (${shortDate(run.created_at)})` : id.slice(0, 8);
}

function populateSelects(): void {
    const previousRun = runSelect.value;
    const previousBaseline = baselineSelect.value;
    runSelect.replaceChildren(
        ...runs.map((run) => new Option(runLabel(run), run.id)),
    );
    baselineSelect.replaceChildren(
        new Option('None (single run)', ''),
        ...runs.map((run) => new Option(runLabel(run), run.id)),
    );
    if (previousRun && runs.some((run) => run.id === previousRun)) runSelect.value = previousRun;
    if (previousBaseline && (previousBaseline === '' || runs.some((run) => run.id === previousBaseline))) {
        baselineSelect.value = previousBaseline;
    }
    refreshSelect(runSelect);
    refreshSelect(baselineSelect);
}

function renderRunsTable(): void {
    const body = requireId('runs-table-body');
    body.replaceChildren(...runs.map((run) => h('tr', { 'data-run-id': run.id },
        h('td', {}, h('code', {}, run.id.slice(0, 8))),
        h('td', {}, run.kind),
        h('td', {}, run.model || '—'),
        h('td', {}, run.task ?? '—'),
        h('td', {}, shortDate(run.created_at)),
        h('td', {}, run.created_by_name ?? '—'),
        h('td', {}, String(run.image_count)),
        h('td', {}, String(run.prediction_count)),
    )));
    requireId('runs-empty').hidden = runs.length > 0;
    evaluateButton.disabled = !writable || runs.length === 0;
    if (!runs.length) {
        runSelect.disabled = true;
        baselineSelect.disabled = true;
    }
}

async function loadRuns(): Promise<void> {
    runs = await api.runs.list(projectName, { limit: 200 });
    populateSelects();
    renderRunsTable();
}

function metric(value: number | null, digits = 3): string {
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
        ['Predictions', task.predictions, baseline?.predictions ?? null, 0],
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
    const head = h('tr', {},
        h('th', { scope: 'col' }, 'Class'),
        h('th', { scope: 'col' }, 'GT'),
        h('th', { scope: 'col' }, 'Pred'),
        h('th', { scope: 'col' }, 'TP'),
        h('th', { scope: 'col' }, 'FP'),
        h('th', { scope: 'col' }, 'FN'),
        h('th', { scope: 'col' }, 'Precision'),
        h('th', { scope: 'col' }, 'Recall'),
        h('th', { scope: 'col' }, 'F1'),
        h('th', { scope: 'col' }, 'AP'),
        baseline ? h('th', { scope: 'col' }, 'Base P') : null,
        baseline ? h('th', { scope: 'col' }, 'Base R') : null,
        baseline ? h('th', { scope: 'col' }, 'Base F1') : null,
        baseline ? h('th', { scope: 'col' }, 'Base AP') : null);
    const rows = items.map((item) => {
        const other = baseByLabel.get(item.label);
        return h('tr', { 'data-class': item.label },
            h('th', { scope: 'row' }, item.label),
            h('td', {}, String(item.ground_truth)),
            h('td', {}, String(item.predictions)),
            h('td', {}, String(item.tp)),
            h('td', {}, String(item.fp)),
            h('td', {}, String(item.fn)),
            h('td', {}, metric(item.precision)),
            h('td', {}, metric(item.recall)),
            h('td', {}, metric(item.f1)),
            h('td', {}, metric(item.ap)),
            baseline ? h('td', {}, metric(other?.precision ?? null)) : null,
            baseline ? h('td', {}, metric(other?.recall ?? null)) : null,
            baseline ? h('td', {}, metric(other?.f1 ?? null)) : null,
            baseline ? h('td', {}, metric(other?.ap ?? null)) : null);
    });
    return scroller('Per class', 'eval-classes',
        h('table', { class: 'vf-table' }, h('thead', {}, head), h('tbody', {}, ...rows)));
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

function itemsTable(
    items: ItemErrorCounts[], baseline: ItemErrorCounts[] | null,
): HTMLElement {
    const baseByKey = new Map((baseline ?? []).map((item) => [`${item.item_id}:${item.filename}`, item]));
    type Row = { key: string; filename: string; gt: number; pred: number; tp: number; fp: number; fn: number; bfp: number; bfn: number };
    const rows: Row[] = items.map((item) => {
        const other = baseByKey.get(`${item.item_id}:${item.filename}`);
        return {
            key: `${item.item_id}:${item.filename}`,
            filename: item.filename,
            gt: item.ground_truth,
            pred: item.predictions,
            tp: item.tp,
            fp: item.fp,
            fn: item.fn,
            bfp: other?.fp ?? 0,
            bfn: other?.fn ?? 0,
        };
    });
    const columns: Array<{ col: string; label: string }> = [
        { col: 'filename', label: 'Image' },
        { col: 'gt', label: 'GT' },
        { col: 'pred', label: 'Pred' },
        { col: 'tp', label: 'TP' },
        { col: 'fp', label: 'FP' },
        { col: 'fn', label: 'FN' },
    ];
    if (baseline) columns.push({ col: 'bfp', label: 'Base FP' }, { col: 'bfn', label: 'Base FN' });
    let sortCol = 'fp';
    let direction: 1 | -1 = -1;
    const headerCells = new Map<string, HTMLElement>();
    const heads = columns.map(({ col, label }) => {
        const button = h('button', { type: 'button', class: 'eval-sort', 'data-col': col }, label);
        const th = h('th', { scope: 'col' }, button);
        headerCells.set(col, th);
        button.addEventListener('click', () => {
            if (sortCol === col) direction = direction === 1 ? -1 : 1;
            else { sortCol = col; direction = col === 'filename' ? 1 : -1; }
            applySort();
        });
        return th;
    });
    const tbody = h('tbody', {});
    function valueOf(row: Row, col: string): number | string {
        if (col === 'filename') return row.filename.toLowerCase();
        return (row as unknown as Record<string, number>)[col] ?? 0;
    }
    function applySort(): void {
        for (const [col, th] of headerCells) {
            if (col === sortCol) th.setAttribute('aria-sort', direction === 1 ? 'ascending' : 'descending');
            else th.removeAttribute('aria-sort');
        }
        const sorted = [...rows].sort((a, b) => {
            const left = valueOf(a, sortCol);
            const right = valueOf(b, sortCol);
            const order = typeof left === 'number' && typeof right === 'number'
                ? left - right
                : String(left).localeCompare(String(right));
            return order * direction || a.filename.localeCompare(b.filename);
        });
        tbody.replaceChildren(...sorted.map((row) => h('tr', { 'data-item': row.key },
            h('td', {}, row.filename),
            h('td', {}, String(row.gt)),
            h('td', {}, String(row.pred)),
            h('td', {}, String(row.tp)),
            h('td', {}, String(row.fp)),
            h('td', {}, String(row.fn)),
            baseline ? h('td', {}, String(row.bfp)) : null,
            baseline ? h('td', {}, String(row.bfn)) : null)));
    }
    applySort();
    return scroller('Per image', 'eval-items',
        h('table', { class: 'vf-table' }, h('thead', {}, h('tr', {}, ...heads)), tbody));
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

function renderTask(task: TaskEvaluation, baseline: TaskEvaluation | null): HTMLElement {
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
            `${plural(task.unannotated, 'image')} with predictions left out: not annotated or approved yet.`) : null,
        summaryTable(task, baseline),
        h('h4', {}, 'Per class'),
        classesTable(task.classes, baseline?.classes ?? null),
        ocrLanguagesTable(task),
        matrices,
        h('h4', {}, 'Per image'),
        h('p', { class: 'vf-muted eval-items-note' }, 'Click a column heading to sort by FP or FN.'),
        itemsTable(task.items, baseline?.items ?? null));
}

function renderEvaluation(evaluation: EvaluationOut, primaryLabel: string, baselineLabel: string): void {
    const card = requireId('results-card');
    const host = requireId('evaluation-results');
    card.hidden = false;
    requireId('results-meta').textContent = `${primaryLabel}${evaluation.baseline ? ` vs ${baselineLabel}` : ''}`;
    const baselineByTask = new Map((evaluation.baseline?.tasks ?? []).map((task) => [task.task, task]));
    const sections = evaluation.result.tasks.map((task) =>
        renderTask(task, baselineByTask.get(task.task) ?? null));
    host.replaceChildren(
        h('p', { class: 'vf-muted eval-note' },
            `Evaluation #${evaluation.id} · run ${evaluation.run_id}`
            + (evaluation.baseline_run_id ? ` · baseline ${evaluation.baseline_run_id}` : '')
            + ` · ${shortDate(evaluation.created_at)}`),
        ...(sections.length ? sections : [h('p', { class: 'vf-muted' }, 'This project has no task to evaluate.')]));
}

function renderSaved(evaluations: EvaluationOut[]): void {
    const body = requireId('evaluations-table-body');
    body.replaceChildren(...evaluations.map((item) => h('tr', { 'data-evaluation-id': String(item.id) },
        h('td', {}, String(item.id)),
        h('td', {}, item.run_id.slice(0, 8)),
        h('td', {}, item.baseline_run_id ? item.baseline_run_id.slice(0, 8) : '—'),
        h('td', {}, item.task ?? 'all'),
        h('td', {}, shortDate(item.created_at)),
        h('td', {}, item.created_by_name ?? '—'),
        h('td', {}, h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm eval-open', 'data-evaluation-id': String(item.id),
            onclick: () => void openSaved(item),
        }, 'Open')))));
    requireId('evaluations-empty').hidden = evaluations.length > 0;
}

async function loadSaved(): Promise<void> {
    renderSaved(await api.runs.evaluations(projectName, { limit: 30 }));
}

async function openSaved(item: EvaluationOut): Promise<void> {
    try {
        const evaluation = await api.runs.evaluation(projectName, item.id);
        renderEvaluation(evaluation, runName(evaluation.run_id), runName(evaluation.baseline_run_id ?? ''));
        requireId('results-card').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (error) {
        notifyError('Could not load the evaluation', error);
    }
}

requireId<HTMLFormElement>('evaluate-form').addEventListener('submit', (event) => {
    event.preventDefault();
    const runId = runSelect.value;
    if (!runId) {
        feedback.textContent = 'Choose a run to evaluate.';
        return;
    }
    const baseline = baselineSelect.value || null;
    if (baseline === runId) {
        feedback.textContent = 'Pick a different baseline run, or none.';
        return;
    }
    const iou = Number(requireId<HTMLInputElement>('runs-iou').value);
    const confidence = Number(requireId<HTMLInputElement>('runs-confidence').value);
    if (!Number.isFinite(iou) || iou < 0.05 || iou > 0.95) {
        feedback.textContent = 'IoU threshold must be between 0.05 and 0.95.';
        return;
    }
    if (!Number.isFinite(confidence) || confidence < 0 || confidence > 1) {
        feedback.textContent = 'Confidence floor must be between 0 and 1.';
        return;
    }
    evaluateButton.disabled = true;
    feedback.textContent = 'Evaluating…';
    void api.runs.evaluate(projectName, runId, {
        baseline_run_id: baseline,
        iou_threshold: iou,
        confidence_threshold: confidence,
    }).then(async (evaluation: EvaluationOut) => {
        renderEvaluation(evaluation, runName(runId), baseline ? runName(baseline) : '');
        feedback.textContent = `Saved evaluation #${evaluation.id}.`;
        await loadSaved();
        requireId('results-card').scrollIntoView({ behavior: 'smooth', block: 'start' });
    }).catch((error: unknown) => {
        feedback.textContent = errorText(error);
        notifyError('Could not evaluate the run', error);
    }).finally(() => {
        evaluateButton.disabled = !writable || runs.length === 0;
    });
});

initSteppers();
initSelects(requireId('evaluate-form'));
void (async () => {
    try {
        await loadRuns();
        await loadSaved();
    } catch (error) {
        feedback.textContent = errorText(error);
        notifyError('Could not load the prediction runs', error);
    }
})();
