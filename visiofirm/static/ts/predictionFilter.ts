import { drawImage } from './annotationDrawing.js';
import { byId, initPopover, plural, requireId } from './dom.js';
import {
    annotations, classColors, passesPredictionFilter, predictionFilter, predictionSource,
    type PredictionSource,
} from './globals.js';
import { refreshBoxFilters } from './viewModes.js';

/**
 * The predictions filter: by confidence, by class and by source, with the
 * counts on this image. It lives in the editor's header as one button whose
 * label says how many predictions are shown.
 */

const SOURCE_LABEL: Record<PredictionSource, string> = { model: 'Model', agent: 'Assistant' };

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

/** Bring the button's label and the panel's counts up to date with the current image. */
export function updateAnnotationSummary(): void {
    const summary = byId('annotation-summary');
    if (!summary) return;
    const predictions = annotations.filter((anno) => anno.isPreannotation);
    const shown = predictions.filter(passesPredictionFilter).length;
    summary.textContent = predictions.length
        ? `${shown} of ${plural(predictions.length, 'prediction')}`
        : 'No predictions';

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

export function initPredictionFilter(): void {
    const root = byId('prediction-filter');
    if (!root) return;
    initPopover(root);
    const show = requireId<HTMLInputElement>('pf-show');
    const slider = requireId<HTMLInputElement>('pf-confidence');
    const value = requireId('pf-confidence-value');
    // The page starts the slider where the project's settings say review begins.
    predictionFilter.minConfidence = Number(slider.value);
    show.addEventListener('change', () => {
        predictionFilter.show = show.checked;
        root.classList.toggle('is-off', !show.checked);
        applied();
    });
    slider.addEventListener('input', () => {
        predictionFilter.minConfidence = Number(slider.value);
        value.textContent = predictionFilter.minConfidence.toFixed(2);
        applied();
    });
}
