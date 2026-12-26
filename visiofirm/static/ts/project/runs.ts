import { api } from '../core/api.js';
import { errorText, h, requireId } from '../core/dom.js';
import { onSubmit } from '../ui/busy.js';
import { initSelects, refreshSelect } from '../ui/select.js';
import { initSteppers } from '../ui/stepper.js';
import { failedLine, loadingLine, menuSays } from '../ui/listState.js';
import { latest } from '../core/latest.js';
import { notifyError } from '../ui/tray.js';
import type { EvaluationOut, EvaluationRequest, PredictionRunOut } from '../core/types.js';
import { renderTask } from './evaluation.js';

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
    evaluateButton.disabled = !writable || runs.length === 0;
    runSelect.disabled = baselineSelect.disabled = !runs.length;
    if (!runs.length) for (const select of [runSelect, baselineSelect]) menuSays(select, 'No model runs yet');
}

/** What an evaluation measured in an earlier way is not good for, and a button that measures it again. */
function outdatedNote(evaluation: EvaluationOut): HTMLElement {
    const again = evaluation.repeatable && writable;
    return h('div', { class: 'vf-callout eval-outdated' },
        h('p', {}, 'Measured in an earlier way: do not compare these figures with those of a newer evaluation. '
            + (evaluation.repeatable
                ? 'Evaluating again uses the Final annotations of today.'
                : 'Its suggestions are no longer all stored, so it cannot be evaluated again.')),
        again ? h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm', id: 'evaluate-again',
            onclick: () => void measure(evaluation.run_id, {
                task: evaluation.task,
                baseline_run_id: evaluation.baseline_run_id,
                iou_threshold: Number(evaluation.parameters.iou_threshold ?? 0.5),
                confidence_threshold: Number(evaluation.parameters.confidence_threshold ?? 0),
            }),
        }, 'Evaluate again') : null);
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
        ...(evaluation.outdated ? [outdatedNote(evaluation)] : []),
        ...(sections.length ? sections : [h('p', { class: 'vf-muted' }, 'This project has no task to evaluate.')]));
}

function renderSaved(evaluations: EvaluationOut[]): void {
    const body = requireId('evaluations-table-body');
    body.replaceChildren(...evaluations.map((item) => h('tr', { 'data-evaluation-id': String(item.id) },
        h('td', {}, String(item.id)),
        h('td', {}, item.run_id.slice(0, 8)),
        h('td', {}, item.baseline_run_id ? item.baseline_run_id.slice(0, 8) : '—'),
        h('td', {}, item.task ?? 'all'),
        h('td', {}, shortDate(item.created_at),
            item.outdated ? h('span', { class: 'eval-badge eval-badge--outdated' }, 'earlier way') : null),
        h('td', {}, item.created_by_name ?? '—'),
        h('td', {}, h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm eval-open', 'data-evaluation-id': String(item.id),
            onclick: () => void openSaved(item),
        }, 'Open')))));
}

/** One of the page's lists, and under it how it is: `read` answers what to say when there is nothing in it. */
async function load(state: string, what: string, read: () => Promise<string>): Promise<void> {
    const line = requireId(state);
    line.replaceChildren(loadingLine(what));
    try {
        const empty = await read();
        line.replaceChildren(...(empty ? [h('p', { class: 'vf-muted' }, empty)] : []));
    } catch (error) {
        console.error(`Could not load ${what}:`, error);
        line.replaceChildren(failedLine(what, () => void load(state, what, read)));
    }
}
const loadRuns = (): Promise<void> => load('runs-state', 'the model runs', async () => {
    menuSays(runSelect, 'Loading…');
    runs = await api.runs.list(projectName, { limit: 200 });
    populateSelects();
    renderRunsTable();
    return runs.length ? '' : 'No model runs yet. Pre-annotate the images, or let the assistant suggest, and the run is listed here.';
});
const lists = latest();
const loadSaved = (): Promise<void> => load('evaluations-state', 'the saved evaluations', async () => {
    const isLatest = lists.begin();
    const saved = await api.runs.evaluations(projectName, { limit: 30 });
    if (isLatest()) renderSaved(saved);
    return saved.length ? '' : 'No evaluation saved yet.';
});

const evaluationsAsked = latest();

async function openSaved(item: EvaluationOut): Promise<void> {
    const isLatest = evaluationsAsked.begin();
    try {
        const evaluation = await api.runs.evaluation(projectName, item.id);
        if (!isLatest()) return;
        renderEvaluation(evaluation, runName(evaluation.run_id), runName(evaluation.baseline_run_id ?? ''));
        requireId('results-card').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (error) {
        if (isLatest()) notifyError('Could not load the evaluation', error, { retry: () => void openSaved(item) });
    }
}

/** What the form asks for, or why it cannot be. */
function asked(): { runId: string; request: EvaluationRequest } | string {
    const runId = runSelect.value;
    const baseline = baselineSelect.value || null;
    const iou = Number(requireId<HTMLInputElement>('runs-iou').value);
    const confidence = Number(requireId<HTMLInputElement>('runs-confidence').value);
    if (!runId) return 'Choose a run to evaluate.';
    if (baseline === runId) return 'Pick a different baseline run, or none.';
    if (!Number.isFinite(iou) || iou < 0.05 || iou > 0.95) return 'IoU threshold must be between 0.05 and 0.95.';
    if (!Number.isFinite(confidence) || confidence < 0 || confidence > 1) return 'Confidence floor must be between 0 and 1.';
    return { runId, request: { baseline_run_id: baseline, iou_threshold: iou, confidence_threshold: confidence } };
}

async function evaluate(): Promise<void> {
    const wanted = asked();
    if (typeof wanted === 'string') {
        feedback.textContent = wanted;
        return;
    }
    await measure(wanted.runId, wanted.request);
}

async function measure(runId: string, request: EvaluationRequest): Promise<void> {
    feedback.textContent = 'Evaluating…';
    const isLatest = evaluationsAsked.begin();
    try {
        const evaluation = await api.runs.evaluate(projectName, runId, request);
        feedback.textContent = `Saved evaluation #${evaluation.id}.`;
        await loadSaved();
        // Another one was opened meanwhile: this one is in the list.
        if (!isLatest()) return;
        renderEvaluation(evaluation, runName(runId), runName(request.baseline_run_id ?? ''));
        requireId('results-card').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (error) {
        feedback.textContent = errorText(error);
        notifyError('Could not evaluate the run', error);
    }
}

const form = requireId<HTMLFormElement>('evaluate-form');
onSubmit(form, evaluate);
initSteppers();
initSelects(form);
void loadRuns().then(loadSaved);
