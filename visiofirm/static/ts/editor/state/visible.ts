/** Which annotations show: the predictions filter, the classes hidden in the class bar, the objects hidden one by one, and the other tasks. */
import type { Annotation } from '../../core/types.js';
import { isMarked } from './objectMarks.js';
import { config } from './page.js';
import { requestDraw } from './redraw.js';
import { ownTask, work } from './task.js';

/** Who made a prediction: an origin like `model:yolo26n` or `agent:run-4` reduced to its kind. */
export type PredictionSource = 'model' | 'agent';

interface PredictionFilter {
    show: boolean;
    minConfidence: number;
    hiddenClasses: ReadonlySet<string>;
    hiddenOrigins: ReadonlySet<PredictionSource>;
    /** Show only this prediction run; null shows every run. */
    runId: string | null;
    /** False while reveal-on-demand keeps this image's predictions hidden. */
    revealed: boolean;
}

/** The project hides an image's predictions until a first draw, or until asked for. */
export const revealOnDemand = config.revealPredictions === 'on_demand';

const filter: PredictionFilter = {
    show: true, minConfidence: 0.4, hiddenClasses: new Set(), hiddenOrigins: new Set(), runId: null,
    revealed: !revealOnDemand,
};

/**
 * Which predictions are shown. Approving keeps exactly these and drops the
 * rest, so what the annotator sees is what gets saved.
 */
export const predictionFilter: Readonly<PredictionFilter> = filter;

export function changePredictionFilter(change: Partial<PredictionFilter>): void {
    Object.assign(filter, change);
    requestDraw();
}

export function predictionSource(annotation: Annotation): PredictionSource {
    return annotation.origin?.startsWith('agent') ? 'agent' : 'model';
}

/** Whether the confidence, class, source and run filters keep this annotation (no reveal gate). */
export function passesPredictionSelection(annotation: Annotation): boolean {
    if (!annotation.isPreannotation) return true;
    return filter.show && (annotation.confidence ?? 0) >= filter.minConfidence
        && !filter.hiddenClasses.has(annotation.label) && !filter.hiddenOrigins.has(predictionSource(annotation))
        && (filter.runId === null || (annotation.run_id ?? null) === filter.runId);
}

/** Whether the canvas shows it: the selection filters plus reveal-on-demand. */
export function passesPredictionFilter(annotation: Annotation): boolean {
    if (!annotation.isPreannotation) return true;
    return filter.revealed && passesPredictionSelection(annotation);
}

const hiddenClasses = new Set<string>();

export const isClassHidden = (name: string): boolean => hiddenClasses.has(name);

/** Hide a class's objects, or show them again; true when they are now hidden. */
export function toggleClassHidden(name: string): boolean {
    requestDraw();
    if (hiddenClasses.delete(name)) return false;
    hiddenClasses.add(name);
    return true;
}

/** Whether the filters, the classes hidden and the other tasks let it show: it does, unless it is hidden itself. */
function mayShow(annotation: Annotation): boolean {
    if (!ownTask(annotation)) return work.others !== 'hidden' && passesPredictionFilter(annotation);
    return !hiddenClasses.has(annotation.label) && passesPredictionFilter(annotation);
}

/** Whether the canvas, the 3D view and hit-testing should show an annotation. */
export const isAnnotationVisible = (annotation: Annotation): boolean => !isMarked('hidden', annotation) && mayShow(annotation);

/** The active task's objects, or any task's shown in full. */
const inReach = (annotation: Annotation): boolean => ownTask(annotation) || work.others === 'full';

/** Whether a click may pick it. */
export const isAnnotationPickable = (annotation: Annotation): boolean =>
    isAnnotationVisible(annotation) && inReach(annotation) && !isMarked('locked', annotation);

/** Whether the list of the objects has it: what a click could pick, and what is hidden or locked there. */
export const isAnnotationListed = (annotation: Annotation): boolean => mayShow(annotation) && inReach(annotation);
