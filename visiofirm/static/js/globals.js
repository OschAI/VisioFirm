/**
 * Mutable state shared across the image-annotation modules.
 *
 * Every binding is annotated: an inferred `let x = null` is typed `null`, so
 * the first real assignment is an error and the module reads as if nothing
 * were ever stored in it. The setters exist because ES modules export
 * bindings read-only -- importers cannot assign to them directly.
 */
import { readConfig, requireId } from './dom.js';
export let setupType = null;
export let annotationCache = {};
export let currentImageKey = null;
export let currentImageIndex = -1;
export let thumbnailImages = [];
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
export let isRightClickEditing = false;
export let clipboardImageResolution = { width: 0, height: 0 };
export let gridEnabled = false;
export const gridSize = 5;
export let classColors = {};
export let isRotating = false;
export let initialRotation = 0;
export let initialCorners = [];
export let preannotations = [];
export let confidenceThreshold = 0.4;
export let selectedClass = null;
export let worker = null;
export let selectedLabel = null;
export let hiddenAnnotationLabels = new Set();
export function setSelectedLabel(value) { selectedLabel = value; }
export function setInitialRotation(value) { initialRotation = value; }
export function setInitialCorners(value) { initialCorners = value; }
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
export function setCurrentImage(value) { currentImage = value; }
export function setCurrentImageIndex(value) { currentImageIndex = value; }
export function setGridEnabled(value) { gridEnabled = value; }
export function setCurrentAnnotation(value) { currentAnnotation = value; }
export function setIsDragging(value) { isDragging = value; }
export function setStartX(value) { startX = value; }
export function setStartY(value) { startY = value; }
export function setSelectedPointIndex(value) { selectedPointIndex = value; }
export function setIsRightClickEditing(value) { isRightClickEditing = value; }
export function setUndoStack(value) { undoStack = value; }
export function setIsRotating(value) { isRotating = value; }
export function setSetupType(value) { setupType = value; }
export function setThumbnailImages(value) { thumbnailImages = value; }
export function setCanvas(value) { canvas = value; }
export function setCtx(value) { ctx = value; }
export function setViewport(value) { viewport = value; }
export function setClipboardImageResolution(value) {
    clipboardImageResolution = value;
}
export function setClassColors(value) { classColors = value; }
export function setSelectedClass(value) { selectedClass = value; }
export function setPreannotations(value) { preannotations = value; }
export function setConfidenceThreshold(value) { confidenceThreshold = value; }
export function setWorker(value) { worker = value; }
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
export function clearHiddenAnnotationLabels() { hiddenAnnotationLabels = new Set(); }
export function initGlobals() {
    const config = readConfig();
    setupType = config.setupType ?? null;
    classColors = {};
    const classes = config.classes ?? [];
    if (classes.length > 0)
        setSelectedClass(classes[0]);
    for (const cls of classes)
        classColors[cls] = getClassColor(cls);
    thumbnailImages = Array.from(document.querySelectorAll('#annotation-view .thumbnail-image img'));
    canvas = requireId('labeling-canvas');
    ctx = canvas.getContext('2d');
    mode = setupType === 'Segmentation' ? 'polygon' : 'rect';
    if (setupType === 'Classification')
        mode = 'select';
}
export function updateTagHighlights() {
    document.querySelectorAll('.class-tag').forEach(t => t.classList.remove('highlighted'));
    if (selectedAnnotation) {
        const tag = document.querySelector(`.class-tag[data-class="${selectedAnnotation.label}"]`);
        if (tag)
            tag.classList.add('highlighted');
    }
}
/** A stable colour per class name, so the same label looks the same everywhere. */
function getClassColor(className) {
    const hash = [...className].reduce((acc, char) => char.charCodeAt(0) + ((acc << 5) - acc), 0);
    const r = (hash & 0xFF0000) >> 16;
    const g = (hash & 0x00FF00) >> 8;
    const b = hash & 0x0000FF;
    return `rgba(${r}, ${g}, ${b}, 0.95)`;
}
export function setAnnotationCache(newCache) {
    annotationCache = newCache;
}
//# sourceMappingURL=globals.js.map