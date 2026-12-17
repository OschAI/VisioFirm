/**
 * Mutable state shared across the image-annotation modules.
 *
 * Every binding is annotated: an inferred `let x = null` is typed `null`, so
 * the first real assignment is an error and the module reads as if nothing
 * were ever stored in it. The setters exist because ES modules export
 * bindings read-only -- importers cannot assign to them directly.
 */
import { classColour, setCurrentStyleConfig } from './annotationStyles.js';
import { annotationTypeUI } from './annotypes/registry.js';
import { rememberTasks } from './api.js';
import { readConfig, requireId } from './dom.js';
/** What the project annotates: images, or 3D scenes. */
export let media = 'image';
/** The project's tasks, in order; the editor works on one at a time. */
export let tasks = [];
export let activeTask = null;
/** The active task's type: its tools and what it stores. */
export let activeType = annotationTypeUI('box');
export let otherTasks = 'dimmed';
/** The project's folder name, which is what the API routes on. */
export let projectName = '';
/** Per edit key, the page's copy of an image left before the server had it. */
export const annotationCache = {};
export let currentImageKey = null;
/** The image in view as the tab in view edits it: what its unsaved edits, its undo steps and its saves go by. */
export let currentEditKey = '';
export let currentImageIndex = -1;
export let canvas = null;
export let ctx = null;
export let viewport = {
    x: 0, y: 0, zoom: 1, minZoom: .1, maxZoom: 20, fitZoom: 1, width: 0, height: 0,
};
export let currentImage = null;
export let mode = 'rect';
/** The tab in view is someone else's annotation: it can be looked at, not changed. */
export let readOnly = false;
export let annotations = [];
export let currentAnnotation = null;
export let isDrawing = false;
export let isDragging = false;
export let startX = 0;
export let startY = 0;
export let selectedAnnotation = null;
export let selectedPointIndex = -1;
export let clipboardImageResolution = { width: 0, height: 0 };
export let gridEnabled = false;
export const gridSize = 5;
/** Each class's colour, in the project's class order: the project layout's, or the default palette's. */
export let classColors = {};
export let isRotating = false;
/**
 * Which predictions are shown. Approving keeps exactly these and drops the
 * rest, so what the annotator sees is what gets saved.
 */
export const predictionFilter = {
    show: true,
    minConfidence: 0.4,
    hiddenClasses: new Set(),
    hiddenOrigins: new Set(),
    /** Show only this prediction run; null shows every run. */
    runId: null,
    /** False while reveal-on-demand keeps this image's predictions hidden. */
    revealed: true,
    revealOnDemand: false,
};
export let selectedClass = null;
export let selectedLabel = null;
const hiddenAnnotationLabels = new Set();
export function setSelectedLabel(value) { selectedLabel = value; }
export function setIsDrawing(value) { isDrawing = value; }
export function setMode(value) { mode = value; }
export function setReadOnly(value) { readOnly = value; }
export function setCurrentImageKey(value) { currentImageKey = value; }
export function setCurrentEditKey(value) { currentEditKey = value; }
/** An image's name, from its URL or its edit key. */
export const filenameOf = (key) => decodeURIComponent((key ?? '').split('#')[0].split('/').pop() ?? '');
const annotationListeners = [];
/** Told after the annotations array is replaced (load, undo, delete, duplicate...). */
export function onAnnotationsChange(listener) {
    annotationListeners.push(listener);
}
export function notifyAnnotationsChanged() {
    for (const listener of annotationListeners)
        listener();
}
export function setAnnotations(value) {
    annotations = value;
    notifyAnnotationsChanged();
}
/**
 * Told whenever the selection changes, wherever it changes.
 *
 * One choke point rather than a call beside each of the dozen places that
 * select something: the 3D panel has to follow the canvas as well as the
 * viewer, and chasing every assignment would be a standing invitation to
 * miss one.
 */
const selectionListeners = [];
export function onSelectionChange(listener) {
    selectionListeners.push(listener);
    return () => {
        const at = selectionListeners.indexOf(listener);
        if (at >= 0)
            selectionListeners.splice(at, 1);
    };
}
export function setSelectedAnnotation(value) {
    selectedAnnotation = value;
    for (const listener of selectionListeners)
        listener(value);
}
let otherView = null;
export function setOtherView(view) {
    otherView = view;
}
/** The other view, when it is the one showing. */
export function shownOtherView() {
    return otherView?.open() ? otherView : null;
}
export function setCurrentImage(value) { currentImage = value; }
export function setCurrentImageIndex(value) { currentImageIndex = value; }
export function setGridEnabled(value) { gridEnabled = value; }
export function setCurrentAnnotation(value) { currentAnnotation = value; }
export function setIsDragging(value) { isDragging = value; }
export function setStartX(value) { startX = value; }
export function setStartY(value) { startY = value; }
export function setSelectedPointIndex(value) { selectedPointIndex = value; }
export function setIsRotating(value) { isRotating = value; }
export function setClipboardImageResolution(value) {
    clipboardImageResolution = value;
}
export function setSelectedClass(value) { selectedClass = value; }
export function predictionSource(anno) {
    return anno.origin?.startsWith('agent') ? 'agent' : 'model';
}
/** Whether the confidence, class, source and run filters keep this annotation (no reveal gate). */
export function passesPredictionSelection(anno) {
    if (!anno.isPreannotation)
        return true;
    const f = predictionFilter;
    return f.show && (anno.confidence ?? 0) >= f.minConfidence
        && !f.hiddenClasses.has(anno.label) && !f.hiddenOrigins.has(predictionSource(anno))
        && (f.runId === null || (anno.run_id ?? null) === f.runId);
}
/** Whether the canvas shows it: the selection filters plus reveal-on-demand. */
export function passesPredictionFilter(anno) {
    if (!anno.isPreannotation)
        return true;
    const f = predictionFilter;
    if (f.revealOnDemand && !f.revealed)
        return false;
    return passesPredictionSelection(anno);
}
/** Whether an annotation answers the task being worked on (or the project has only the one). */
export function ownTask(anno) {
    return !anno.task || anno.task === activeTask?.key;
}
/** The type of the task an annotation answers. */
export function typeOf(anno) {
    if (ownTask(anno))
        return activeType;
    return annotationTypeUI(tasks.find(task => task.key === anno.task)?.type ?? '');
}
/** File a new annotation under the task being worked on. */
export function claim(anno) {
    anno.task ??= activeTask?.key;
    return anno;
}
/** The class schema (attributes and skeleton) of an annotation's task and class. */
export function schemaFor(anno) {
    const task = ownTask(anno) ? activeTask : tasks.find(candidate => candidate.key === anno.task);
    return task?.class_schemas?.[anno.label];
}
/** Whether a click may pick it: the active task's, or any task's shown in full. */
export function isAnnotationPickable(anno) {
    return isAnnotationVisible(anno) && (ownTask(anno) || otherTasks === 'full');
}
export function setOtherTasks(value) { otherTasks = value; }
/**
 * Work on another task: its classes fill the class bar and its first tool is in hand.
 * The class, label and selection are the new task's to pick.
 */
export function setActiveTask(task) {
    activeTask = task;
    activeType = annotationTypeUI(task.type);
    classColors = Object.fromEntries(task.classes.map(cls => [cls, classColour(cls)]));
    setSelectedClass(task.classes[0] ?? null);
    mode = activeType.tools[0];
}
/** Whether the canvas, the 3D view and hit-testing should show an annotation. */
export function isAnnotationVisible(anno) {
    if (!ownTask(anno))
        return otherTasks !== 'hidden' && passesPredictionFilter(anno);
    return !hiddenAnnotationLabels.has(anno.label) && passesPredictionFilter(anno);
}
export function isAnnotationLabelHidden(label) {
    return hiddenAnnotationLabels.has(label);
}
export function toggleHiddenAnnotationLabel(label) {
    if (hiddenAnnotationLabels.has(label)) {
        hiddenAnnotationLabels.delete(label);
        return false;
    }
    hiddenAnnotationLabels.add(label);
    return true;
}
export function initGlobals() {
    const config = readConfig();
    media = config.media;
    projectName = config.projectName;
    tasks = config.tasks;
    rememberTasks(tasks);
    // Every task's classes, so a label keeps its colour whichever task is in view.
    setCurrentStyleConfig(config.annotationStyleConfig, tasks.flatMap(task => task.classes));
    predictionFilter.revealOnDemand = config.revealPredictions === 'on_demand';
    predictionFilter.revealed = !predictionFilter.revealOnDemand;
    if (tasks.length > 0)
        setActiveTask(tasks[0]);
    canvas = requireId('labeling-canvas');
    ctx = canvas.getContext('2d');
}
//# sourceMappingURL=globals.js.map