import { api } from '../core/api.js';
import { byId, h, initPopover, plural, queryAll, requireId } from '../core/dom.js';
import { asDecimal, bindSlider } from '../ui/slider.js';
import { inView } from './state/image.js';
import { projectName } from './state/page.js';
import { work } from './state/task.js';
import {
    changePredictionFilter, passesPredictionFilter, predictionFilter, predictionSource, revealOnDemand, type PredictionSource,
} from './state/visible.js';
import { failedLine, loadingLine } from '../ui/listState.js';
import { refreshSelect } from '../ui/select.js';
import type { Annotation, PredictionRunOut } from '../core/types.js';
import { refreshBoxFilters } from './views/viewer.js';

/**
 * The predictions filter: by run, confidence, class and source, with the
 * counts on this image. It lives in the editor's header as one button whose
 * label says how many predictions are shown. With reveal-on-demand the
 * predictions start hidden until the annotator draws a first region or asks
 * for them, so they do not anchor the work.
 */

const SOURCE_LABEL: Record<PredictionSource, string> = { model: 'Model', agent: 'Assistant' };

/** The project's runs, fetched once so the picker can name them. */
let projectRuns: PredictionRunOut[] = [];

function applied(): void {
    updateAnnotationSummary();
    refreshBoxFilters();
}

/** A checkbox row: label, count, and whether the thing is shown. */
function option(text: string, count: number, shown: boolean, onChange: (shown: boolean) => void,
                colour?: string): HTMLLabelElement {
    const row = document.createElement('label');
    row.className = 'pf-option';
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.className = 'vf-check';
    box.checked = shown;
    box.addEventListener('change', () => onChange(box.checked));
    const name = document.createElement('span');
    name.className = 'pf-option__name';
    name.textContent = text;
    if (colour) name.style.setProperty('--pf-colour', colour);
    const tally = document.createElement('span');
    tally.className = 'pf-option__count';
    tally.textContent = String(count);
    row.append(box, name, tally);
    return row;
}

function tally<K extends string>(keys: K[]): Map<K, number> {
    const counts = new Map<K, number>();
    for (const key of keys) counts.set(key, (counts.get(key) ?? 0) + 1);
    return counts;
}

/** A set of what is hidden, with one more or one less. */
function withHidden<T>(hidden: ReadonlySet<T>, item: T, shown: boolean): Set<T> {
    return shown ? new Set([...hidden].filter((other) => other !== item)) : new Set([...hidden, item]);
}

function change(filter: Parameters<typeof changePredictionFilter>[0]): void {
    changePredictionFilter(filter);
    applied();
}

function runName(id: string): string {
    const run = projectRuns.find((candidate) => candidate.id === id);
    if (!run) return `Run ${id.slice(0, 6)}`;
    return run.model || run.kind;
}

function runDescription(id: string): string {
    const run = projectRuns.find((candidate) => candidate.id === id);
    if (!run) return '';
    return `${new Date(run.created_at).toLocaleString()} · ${run.kind}`;
}

/** Fill the run picker with the runs that have predictions on this image. */
function updateRunPicker(predictions: Annotation[]): void {
    const section = document.getElementById('pf-runs-section');
    const select = byId<HTMLSelectElement>('pf-run');
    if (!section || !select) return;
    const counts = new Map<string, number>();
    for (const anno of predictions) {
        if (anno.run_id) counts.set(anno.run_id, (counts.get(anno.run_id) ?? 0) + 1);
    }
    if (predictionFilter.runId && !counts.has(predictionFilter.runId)) {
        counts.set(predictionFilter.runId, 0);
    }
    section.hidden = counts.size === 0;
    if (counts.size === 0) {
        changePredictionFilter({ runId: null });
        return;
    }
    const previous = predictionFilter.runId ?? '';
    const order = new Map(projectRuns.map((run, index) => [run.id, index]));
    const ids = [...counts.keys()].sort((a, b) => (order.get(a) ?? 1e9) - (order.get(b) ?? 1e9));
    select.replaceChildren(
        new Option('All runs', ''),
        ...ids.map((id) => {
            const node = new Option(`${runName(id)} · ${plural(counts.get(id) ?? 0, 'suggestion')}`, id);
            const desc = runDescription(id);
            if (desc) node.dataset.desc = desc;
            return node;
        }),
    );
    select.value = previous;
    refreshSelect(select);
}

/** Bring the button's label and the panel's counts up to date with the current image. */
export function updateAnnotationSummary(): void {
    const summary = byId('annotation-summary');
    if (!summary) return;
    const predictions = inView.annotations.filter((anno) => anno.isPreannotation);
    const shown = predictions.filter(passesPredictionFilter).length;
    const hidden = !predictionFilter.revealed && predictions.length > 0;
    const count = `${shown} of ${predictions.length}`;
    summary.replaceChildren(...(!predictions.length ? ['No suggestions'] : hidden ? [`${predictions.length} hidden`]
        : [count, h('span', { class: 'pf-word' }, predictions.length === 1 ? ' suggestion' : ' suggestions')]));
    const reveal = byId<HTMLButtonElement>('reveal-predictions-btn');
    if (reveal) reveal.hidden = !hidden;

    updateRunPicker(predictions);

    const classes = tally(predictions.map((anno) => anno.label));
    const classList = requireId('pf-classes');
    classList.replaceChildren(...[...classes].sort(([a], [b]) => a.localeCompare(b)).map(([label, count]) =>
        option(label, count, !predictionFilter.hiddenClasses.has(label),
               (on) => change({ hiddenClasses: withHidden(predictionFilter.hiddenClasses, label, on) }), work.colours[label])));
    requireId('pf-classes-section').hidden = classes.size === 0;

    // The source only matters when this image has predictions from both.
    const sources = tally(predictions.map(predictionSource));
    requireId('pf-sources').replaceChildren(...[...sources].map(([source, count]) =>
        option(SOURCE_LABEL[source], count, !predictionFilter.hiddenOrigins.has(source),
               (on) => change({ hiddenOrigins: withHidden(predictionFilter.hiddenOrigins, source, on) }))));
    requireId('pf-sources-section').hidden = sources.size < 2;
}

/** Show this image's predictions when reveal-on-demand kept them hidden. */
export function revealPredictions(): void {
    if (!predictionFilter.revealed) change({ revealed: true });
}

/** A new image starts hidden under reveal-on-demand. */
export function resetReveal(): void {
    changePredictionFilter({ revealed: !revealOnDemand });
}

export function initPredictionFilter(): void {
    const root = byId('prediction-filter');
    if (!root) return;
    initPopover(root);
    const show = requireId<HTMLInputElement>('pf-show');
    const slider = requireId<HTMLInputElement>('pf-confidence');
    bindSlider(slider, requireId('pf-confidence-value'), asDecimal);
    // The page starts the slider where the project's settings say review begins.
    changePredictionFilter({ minConfidence: Number(slider.value) });
    show.addEventListener('change', () => {
        root.classList.toggle('is-off', !show.checked);
        queryAll('.pf-section', root).forEach((section) => { section.inert = !show.checked; });
        change({ show: show.checked });
    });
    slider.addEventListener('input', () => change({ minConfidence: Number(slider.value) }));
    const run = byId<HTMLSelectElement>('pf-run');
    run?.addEventListener('change', () => change({ runId: run.value || null }));
    byId('reveal-predictions-btn')?.addEventListener('click', () => revealPredictions());
    void loadRunNames();
}

/** The names of the model runs, asked once: until they are here the picker has their short ids, and says why. */
async function loadRunNames(): Promise<void> {
    const state = byId('pf-runs-state');
    state?.replaceChildren(loadingLine('the model runs'));
    try {
        projectRuns = await api.runs.list(projectName, { limit: 200 });
        state?.replaceChildren();
    } catch {
        state?.replaceChildren(failedLine('the model runs', () => void loadRunNames()));
        return;
    }
    updateAnnotationSummary();
}
