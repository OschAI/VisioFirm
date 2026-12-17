import { api } from './api.js';
import { drawImage } from './annotationDrawing.js';
import { byId, initPopover, plural, queryAll, requireId } from './dom.js';
import { asDecimal, bindSlider } from './slider.js';
import {
    annotations, classColors, passesPredictionFilter, predictionFilter, predictionSource, projectName,
    type PredictionSource,
} from './globals.js';
import { refreshSelect } from './ui/select.js';
import type { PredictionRunOut } from './types.js';
import { refreshBoxFilters } from './viewModes.js';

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
    drawImage();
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

function toggle<T>(set: Set<T>, item: T, shown: boolean): void {
    if (shown) set.delete(item);
    else set.add(item);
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
function updateRunPicker(predictions: typeof annotations): void {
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
        predictionFilter.runId = null;
        return;
    }
    const previous = predictionFilter.runId ?? '';
    const order = new Map(projectRuns.map((run, index) => [run.id, index]));
    const ids = [...counts.keys()].sort((a, b) => (order.get(a) ?? 1e9) - (order.get(b) ?? 1e9));
    select.replaceChildren(
        new Option('All runs', ''),
        ...ids.map((id) => {
            const node = new Option(`${runName(id)} · ${plural(counts.get(id) ?? 0, 'prediction')}`, id);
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
    const predictions = annotations.filter((anno) => anno.isPreannotation);
    const shown = predictions.filter(passesPredictionFilter).length;
    const hidden = predictionFilter.revealOnDemand && !predictionFilter.revealed && predictions.length > 0;
    summary.textContent = predictions.length
        ? (hidden ? `${predictions.length} hidden` : `${shown} of ${plural(predictions.length, 'prediction')}`)
        : 'No predictions';
    const reveal = byId<HTMLButtonElement>('reveal-predictions-btn');
    if (reveal) reveal.hidden = !hidden;

    updateRunPicker(predictions);

    const classes = tally(predictions.map((anno) => anno.label));
    const classList = requireId('pf-classes');
    classList.replaceChildren(...[...classes].sort(([a], [b]) => a.localeCompare(b)).map(([label, count]) =>
        option(label, count, !predictionFilter.hiddenClasses.has(label),
               (on) => toggle(predictionFilter.hiddenClasses, label, on), classColors[label])));
    requireId('pf-classes-section').hidden = classes.size === 0;

    // The source only matters when this image has predictions from both.
    const sources = tally(predictions.map(predictionSource));
    requireId('pf-sources').replaceChildren(...[...sources].map(([source, count]) =>
        option(SOURCE_LABEL[source], count, !predictionFilter.hiddenOrigins.has(source),
               (on) => toggle(predictionFilter.hiddenOrigins, source, on))));
    requireId('pf-sources-section').hidden = sources.size < 2;
}

/** Show this image's predictions when reveal-on-demand kept them hidden. */
export function revealPredictions(): void {
    if (!predictionFilter.revealOnDemand || predictionFilter.revealed) return;
    predictionFilter.revealed = true;
    applied();
}

/** A new image starts hidden under reveal-on-demand. */
export function resetReveal(): void {
    predictionFilter.revealed = !predictionFilter.revealOnDemand;
}

export function initPredictionFilter(): void {
    const root = byId('prediction-filter');
    if (!root) return;
    initPopover(root);
    const show = requireId<HTMLInputElement>('pf-show');
    const slider = requireId<HTMLInputElement>('pf-confidence');
    bindSlider(slider, requireId('pf-confidence-value'), asDecimal);
    // The page starts the slider where the project's settings say review begins.
    predictionFilter.minConfidence = Number(slider.value);
    show.addEventListener('change', () => {
        predictionFilter.show = show.checked;
        root.classList.toggle('is-off', !show.checked);
        queryAll('.pf-section', root).forEach((section) => { section.inert = !show.checked; });
        applied();
    });
    slider.addEventListener('input', () => {
        predictionFilter.minConfidence = Number(slider.value);
        applied();
    });
    const run = byId<HTMLSelectElement>('pf-run');
    run?.addEventListener('change', () => {
        predictionFilter.runId = run.value || null;
        applied();
    });
    byId('reveal-predictions-btn')?.addEventListener('click', () => revealPredictions());
    // Run names load once; the picker fills as soon as they arrive.
    void api.runs.list(projectName, { limit: 200 }).then((found) => {
        projectRuns = found;
        if (document.getElementById('annotation-summary')) updateAnnotationSummary();
    }).catch(() => { /* the picker falls back to short run ids */ });
}
