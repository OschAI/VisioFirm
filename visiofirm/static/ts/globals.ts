/**
 * Mutable state shared across the image-annotation modules.
 *
 * Every binding is annotated: an inferred `let x = null` is typed `null`, so
 * the first real assignment is an error and the module reads as if nothing
 * were ever stored in it. The setters exist because ES modules export
 * bindings read-only -- importers cannot assign to them directly.
 */

import { classColour, setCurrentStyleConfig } from './annotationStyles.js';
import { annotationTypeUI, type AnnotationTypeUI, type Tool } from './annotypes/registry.js';
import { rememberTasks } from './api.js';
import { readConfig, requireId } from './dom.js';
import type { Annotation, AppConfig, ClassSchema, DraftAnnotation, Media, ProjectTask } from './types.js';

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

/** What the project annotates: images, or 3D scenes. */
export let media: Media = 'image';
/** The project's tasks, in order; the editor works on one at a time. */
export let tasks: ProjectTask[] = [];
export let activeTask: ProjectTask | null = null;
/** The active task's type: its tools and what it stores. */
export let activeType: AnnotationTypeUI = annotationTypeUI('box');
/** How the tasks not being worked on show: not at all, faded, or as they are (and pickable). */
export type OtherTasks = 'hidden' | 'dimmed' | 'full';
export let otherTasks: OtherTasks = 'dimmed';
/** The project's folder name, which is what the API routes on. */
export let projectName = '';
/** Per edit key, the page's copy of an image left before the server had it. */
export const annotationCache: AnnotationCache = {};
export let currentImageKey: string | null = null;
/** The image in view as the tab in view edits it: what its unsaved edits, its undo steps and its saves go by. */
export let currentEditKey = '';
export let currentImageIndex = -1;
export let canvas: HTMLCanvasElement | null = null;
export let ctx: CanvasRenderingContext2D | null = null;
export let viewport: Viewport = {
    x: 0, y: 0, zoom: 1, minZoom: .1, maxZoom: 20, fitZoom: 1, width: 0, height: 0,
};
export let currentImage: HTMLImageElement | null = null;
export let mode: Tool = 'rect';
/** The tab in view is someone else's annotation: it can be looked at, not changed. */
export let readOnly = false;
export let annotations: Annotation[] = [];
export let currentAnnotation: DraftAnnotation | null = null;
export let isDrawing = false;
export let isDragging = false;
export let startX = 0;
export let startY = 0;
export let selectedAnnotation: Annotation | null = null;
export let selectedPointIndex = -1;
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
    /** Show only this prediction run; null shows every run. */
    runId: null as string | null,
    /** False while reveal-on-demand keeps this image's predictions hidden. */
    revealed: true,
    revealOnDemand: false,
};
export let selectedClass: string | null = null;
export let selectedLabel: string | null = null;
const hiddenAnnotationLabels = new Set<string>();

export function setSelectedLabel(value: string | null) { selectedLabel = value; }
export function setIsDrawing(value: boolean) { isDrawing = value; }
export function setMode(value: Tool) { mode = value; }
export function setReadOnly(value: boolean) { readOnly = value; }
export function setCurrentImageKey(value: string | null) { currentImageKey = value; }
export function setCurrentEditKey(value: string) { currentEditKey = value; }

/** An image's name, from its URL or its edit key. */
export const filenameOf = (key: string | null): string =>
    decodeURIComponent((key ?? '').split('#')[0].split('/').pop() ?? '');
const annotationListeners: Array<() => void> = [];

/** Told after the annotations array is replaced (load, undo, delete, duplicate...). */
export function onAnnotationsChange(listener: () => void): void {
    annotationListeners.push(listener);
}

export function notifyAnnotationsChanged(): void {
    for (const listener of annotationListeners) listener();
}

export function setAnnotations(value: Annotation[]) {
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
const selectionListeners: Array<(value: Annotation | null) => void> = [];

export function onSelectionChange(listener: (value: Annotation | null) => void) {
    selectionListeners.push(listener);
    return () => {
        const at = selectionListeners.indexOf(listener);
        if (at >= 0) selectionListeners.splice(at, 1);
    };
}

export function setSelectedAnnotation(value: Annotation | null) {
    selectedAnnotation = value;
    for (const listener of selectionListeners) listener(value);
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

/** Whether the confidence, class, source and run filters keep this annotation (no reveal gate). */
export function passesPredictionSelection(anno: Annotation): boolean {
    if (!anno.isPreannotation) return true;
    const f = predictionFilter;
    return f.show && (anno.confidence ?? 0) >= f.minConfidence
        && !f.hiddenClasses.has(anno.label) && !f.hiddenOrigins.has(predictionSource(anno))
        && (f.runId === null || (anno.run_id ?? null) === f.runId);
}

/** Whether the canvas shows it: the selection filters plus reveal-on-demand. */
export function passesPredictionFilter(anno: Annotation): boolean {
    if (!anno.isPreannotation) return true;
    const f = predictionFilter;
    if (f.revealOnDemand && !f.revealed) return false;
    return passesPredictionSelection(anno);
}

/** Whether an annotation answers the task being worked on (or the project has only the one). */
export function ownTask(anno: Annotation): boolean {
    return !anno.task || anno.task === activeTask?.key;
}

/** The type of the task an annotation answers. */
export function typeOf(anno: Annotation): AnnotationTypeUI {
    if (ownTask(anno)) return activeType;
    return annotationTypeUI(tasks.find(task => task.key === anno.task)?.type ?? '');
}

/** File a new annotation under the task being worked on. */
export function claim<T extends Annotation>(anno: T): T {
    anno.task ??= activeTask?.key;
    return anno;
}

/** The class schema (attributes and skeleton) of an annotation's task and class. */
export function schemaFor(anno: Annotation): ClassSchema | undefined {
    const task = ownTask(anno) ? activeTask : tasks.find(candidate => candidate.key === anno.task);
    return task?.class_schemas?.[anno.label];
}

/** Whether a click may pick it: the active task's, or any task's shown in full. */
export function isAnnotationPickable(anno: Annotation): boolean {
    return isAnnotationVisible(anno) && (ownTask(anno) || otherTasks === 'full');
}

export function setOtherTasks(value: OtherTasks): void { otherTasks = value; }

/**
 * Work on another task: its classes fill the class bar and its first tool is in hand.
 * The class, label and selection are the new task's to pick.
 */
export function setActiveTask(task: ProjectTask): void {
    activeTask = task;
    activeType = annotationTypeUI(task.type);
    classColors = Object.fromEntries(task.classes.map(cls => [cls, classColour(cls)]));
    setSelectedClass(task.classes[0] ?? null);
    mode = activeType.tools[0];
}

/** Whether the canvas, the 3D view and hit-testing should show an annotation. */
export function isAnnotationVisible(anno: Annotation): boolean {
    if (!ownTask(anno)) return otherTasks !== 'hidden' && passesPredictionFilter(anno);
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
    media = config.media;
    projectName = config.projectName;
    tasks = config.tasks;
    rememberTasks(tasks);
    // Every task's classes, so a label keeps its colour whichever task is in view.
    setCurrentStyleConfig(config.annotationStyleConfig, tasks.flatMap(task => task.classes));
    predictionFilter.revealOnDemand = config.revealPredictions === 'on_demand';
    predictionFilter.revealed = !predictionFilter.revealOnDemand;
    if (tasks.length > 0) setActiveTask(tasks[0]);

    canvas = requireId<HTMLCanvasElement>('labeling-canvas');
    ctx = canvas.getContext('2d');
}
