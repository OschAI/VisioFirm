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
import type { Annotation, AppConfig, DraftAnnotation, SetupType } from './types.js';

/** Where an image's annotations are cached, keyed by image path. */
export type AnnotationCache = Record<string, Annotation[]>;

export interface Viewport {
    x: number;
    y: number;
    zoom: number;
    minZoom: number;
    maxZoom: number;
    /** Zoom at which the image fits the canvas; the reset target. */
    fitZoom: number;
    /** Logical (CSS pixel) canvas size. The backing store is this times
     *  devicePixelRatio; drawing code works in logical pixels because
     *  resizeCanvas scales the context once. */
    width: number;
    height: number;
}

export let setupType: SetupType | null = null;
/** The project's folder name, which is what the API routes on. */
export let projectName = '';
export let annotationCache: AnnotationCache = {};
export let currentImageKey: string | null = null;
export let currentImageIndex = -1;
export let canvas: HTMLCanvasElement | null = null;
export let ctx: CanvasRenderingContext2D | null = null;
export let viewport: Viewport = {
    x: 0, y: 0, zoom: 1, minZoom: .1, maxZoom: 20, fitZoom: 1, width: 0, height: 0,
};
export let currentImage: HTMLImageElement | null = null;
export let mode = 'rect';
export let annotations: Annotation[] = [];
export let currentAnnotation: DraftAnnotation | null = null;
export let isDrawing = false;
export let isDragging = false;
export let startX = 0;
export let startY = 0;
export let selectedAnnotation: Annotation | null = null;
export let selectedPointIndex = -1;
/** Per-image undo history, keyed by image path. */
export let undoStack: Record<string, Annotation[][]> = {};
export let clipboardImageResolution = { width: 0, height: 0 };
export let gridEnabled = false;
export const gridSize = 5;
/** Each class's colour, in the project's class order: the project layout's, or the default palette's. */
export let classColors: Record<string, string> = {};
export let isRotating = false;
/**
 * Which predictions are shown. Approving keeps exactly these and drops the
 * rest, so what the annotator sees is what gets saved.
 */
export const predictionFilter = {
    show: true,
    minConfidence: 0.4,
    hiddenClasses: new Set<string>(),
    hiddenOrigins: new Set<PredictionSource>(),
};
export let selectedClass: string | null = null;
export let selectedLabel: string | null = null;
const hiddenAnnotationLabels = new Set<string>();

export function setSelectedLabel(value: string | null) { selectedLabel = value; }
export function setIsDrawing(value: boolean) { isDrawing = value; }
export function setMode(value: string) { mode = value; }
export function setCurrentImageKey(value: string | null) { currentImageKey = value; }
export function setAnnotations(value: Annotation[]) { annotations = value; }
/**
 * Told whenever the selection changes, wherever it changes.
 *
 * One choke point rather than a call beside each of the dozen places that
 * select something: the 3D panel has to follow the canvas as well as the
 * viewer, and chasing every assignment would be a standing invitation to
 * miss one.
 */
let selectionListener: ((value: Annotation | null) => void) | null = null;

export function onSelectionChange(listener: (value: Annotation | null) => void) {
    selectionListener = listener;
}

export function setSelectedAnnotation(value: Annotation | null) {
    selectedAnnotation = value;
    selectionListener?.(value);
}
/**
 * A view that shows the annotations in place of the canvas while it is open:
 * the 3D viewer. The editor's tools, buttons and keys change the annotations
 * as they always do, and ask it to show them instead of redrawing the canvas.
 */
export interface OtherView {
    /** Whether it is the one showing now. */
    open(): boolean;
    /** Show the annotations and the selection as they now are. */
    draw(): void;
    /** Put the camera back where it started. */
    reset(): void;
    /** Move the camera `factor` times nearer. */
    zoom(factor: number): void;
    /** Show or hide its grid, and say which it now is. */
    toggleGrid(): boolean;
}

let otherView: OtherView | null = null;

export function setOtherView(view: OtherView) {
    otherView = view;
}

/** The other view, when it is the one showing. */
export function shownOtherView(): OtherView | null {
    return otherView?.open() ? otherView : null;
}

export function setCurrentImage(value: HTMLImageElement | null) { currentImage = value; }
export function setCurrentImageIndex(value: number) { currentImageIndex = value; }
export function setGridEnabled(value: boolean) { gridEnabled = value; }
export function setCurrentAnnotation(value: DraftAnnotation | null) { currentAnnotation = value; }
export function setIsDragging(value: boolean) { isDragging = value; }
export function setStartX(value: number) { startX = value; }
export function setStartY(value: number) { startY = value; }
export function setSelectedPointIndex(value: number) { selectedPointIndex = value; }
export function setUndoStack(value: Record<string, Annotation[][]>) { undoStack = value; }
export function setIsRotating(value: boolean) { isRotating = value; }
export function setClipboardImageResolution(value: { width: number; height: number }) {
    clipboardImageResolution = value;
}
export function setSelectedClass(value: string | null) { selectedClass = value; }

/** Who made a prediction: an origin like `model:yolo26n` or `agent:run-4` reduced to its kind. */
export type PredictionSource = 'model' | 'agent';
export function predictionSource(anno: Annotation): PredictionSource {
    return anno.origin?.startsWith('agent') ? 'agent' : 'model';
}

export function passesPredictionFilter(anno: Annotation): boolean {
    if (!anno.isPreannotation) return true;
    const f = predictionFilter;
    return f.show && (anno.confidence ?? 0) >= f.minConfidence
        && !f.hiddenClasses.has(anno.label) && !f.hiddenOrigins.has(predictionSource(anno));
}

/** Whether the canvas, the 3D view and hit-testing should show an annotation. */
export function isAnnotationVisible(anno: Annotation): boolean {
    return !hiddenAnnotationLabels.has(anno.label) && passesPredictionFilter(anno);
}

export function isAnnotationLabelHidden(label: string): boolean {
    return hiddenAnnotationLabels.has(label);
}

export function toggleHiddenAnnotationLabel(label: string): boolean {
    if (hiddenAnnotationLabels.has(label)) {
        hiddenAnnotationLabels.delete(label);
        return false;
    }
    hiddenAnnotationLabels.add(label);
    return true;
}

export function initGlobals(): void {
    const config = readConfig<AppConfig>();
    setupType = config.setupType ?? null;
    projectName = config.projectName;
    const classes = config.classes ?? [];
    if (classes.length > 0) setSelectedClass(classes[0]);
    setCurrentStyleConfig(config.annotationStyleConfig, classes);
    classColors = Object.fromEntries(classes.map(cls => [cls, classColour(cls)]));

    canvas = requireId<HTMLCanvasElement>('labeling-canvas');
    ctx = canvas.getContext('2d');
    mode = setupType === 'Segmentation' ? 'polygon' : 'rect';
    if (setupType === 'Classification') mode = 'select';
    if (setupType === 'Semantic Segmentation') mode = 'brush';
}

export function updateTagHighlights(): void {
    document.querySelectorAll<HTMLElement>('.class-tag').forEach(t => t.classList.remove('highlighted'));
    if (selectedAnnotation) {
        const tag = document.querySelector<HTMLElement>(
            `.class-tag[data-class="${selectedAnnotation.label}"]`,
        );
        if (tag) tag.classList.add('highlighted');
    }
}


export function setAnnotationCache(newCache: AnnotationCache): void {
    annotationCache = newCache;
}
