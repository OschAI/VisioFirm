/**
 * Mutable state shared across the image-annotation modules.
 *
 * Every binding is annotated: an inferred `let x = null` is typed `null`, so
 * the first real assignment is an error and the module reads as if nothing
 * were ever stored in it. The setters exist because ES modules export
 * bindings read-only -- importers cannot assign to them directly.
 */
import { classColour, setCurrentStyleConfig } from './annotationStyles.js';
import { readConfig, requireId } from './dom.js';
export let setupType = null;
/** The project's folder name, which is what the API routes on. */
export let projectName = '';
export let annotationCache = {};
export let currentImageKey = null;
export let currentImageIndex = -1;
export let canvas = null;
export let ctx = null;
export let viewport = {
    x: 0, y: 0, zoom: 1, minZoom: .1, maxZoom: 20, fitZoom: 1, width: 0, height: 0,
};
export let currentImage = null;
export let mode = 'rect';
export let annotations = [];
export let currentAnnotation = null;
export let isDrawing = false;
export let isDragging = false;
export let startX = 0;
export let startY = 0;
export let selectedAnnotation = null;
export let selectedPointIndex = -1;
/** Per-image undo history, keyed by image path. */
export let undoStack = {};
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
};
export let selectedClass = null;
export let selectedLabel = null;
const hiddenAnnotationLabels = new Set();
export function setSelectedLabel(value) { selectedLabel = value; }
export function setIsDrawing(value) { isDrawing = value; }
export function setMode(value) { mode = value; }
export function setCurrentImageKey(value) { currentImageKey = value; }
export function setAnnotations(value) { annotations = value; }
/**
 * Told whenever the selection changes, wherever it changes.
 *
 * One choke point rather than a call beside each of the dozen places that
 * select something: the 3D panel has to follow the canvas as well as the
 * viewer, and chasing every assignment would be a standing invitation to
 * miss one.
 */
let selectionListener = null;
export function onSelectionChange(listener) {
    selectionListener = listener;
}
export function setSelectedAnnotation(value) {
    selectedAnnotation = value;
    selectionListener?.(value);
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
export function setUndoStack(value) { undoStack = value; }
export function setIsRotating(value) { isRotating = value; }
export function setClipboardImageResolution(value) {
    clipboardImageResolution = value;
}
export function setSelectedClass(value) { selectedClass = value; }
export function predictionSource(anno) {
    return anno.origin?.startsWith('agent') ? 'agent' : 'model';
}
export function passesPredictionFilter(anno) {
    if (!anno.isPreannotation)
        return true;
    const f = predictionFilter;
    return f.show && (anno.confidence ?? 0) >= f.minConfidence
        && !f.hiddenClasses.has(anno.label) && !f.hiddenOrigins.has(predictionSource(anno));
}
/** Whether the canvas, the 3D view and hit-testing should show an annotation. */
export function isAnnotationVisible(anno) {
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
    setupType = config.setupType ?? null;
    projectName = config.projectName;
    const classes = config.classes ?? [];
    if (classes.length > 0)
        setSelectedClass(classes[0]);
    setCurrentStyleConfig(config.annotationStyleConfig, classes);
    classColors = Object.fromEntries(classes.map(cls => [cls, classColour(cls)]));
    canvas = requireId('labeling-canvas');
    ctx = canvas.getContext('2d');
    mode = setupType === 'Segmentation' ? 'polygon' : 'rect';
    if (setupType === 'Classification')
        mode = 'select';
    if (setupType === 'Semantic Segmentation')
        mode = 'brush';
}
export function updateTagHighlights() {
    document.querySelectorAll('.class-tag').forEach(t => t.classList.remove('highlighted'));
    if (selectedAnnotation) {
        const tag = document.querySelector(`.class-tag[data-class="${selectedAnnotation.label}"]`);
        if (tag)
            tag.classList.add('highlighted');
    }
}
export function setAnnotationCache(newCache) {
    annotationCache = newCache;
}
//# sourceMappingURL=globals.js.map