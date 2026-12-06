/**
 * Mutable state shared across the image-annotation modules.
 *
 * Every binding is annotated: an inferred `let x = null` is typed `null`, so
 * the first real assignment is an error and the module reads as if nothing
 * were ever stored in it. The setters exist because ES modules export
 * bindings read-only -- importers cannot assign to them directly.
 */

import { readConfig, requireId } from './dom.js';
import type { Annotation, AppConfig, DraftAnnotation, Point, SetupType } from './types.js';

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
export let annotationCache: AnnotationCache = {};
export let currentImageKey: string | null = null;
export let currentImageIndex = -1;
export let thumbnailImages: HTMLImageElement[] = [];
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
export let isRightClickEditing = false;
export let clipboardImageResolution = { width: 0, height: 0 };
export let gridEnabled = false;
export const gridSize = 5;
export let classColors: Record<string, string> = {};
export let isRotating = false;
export let initialRotation = 0;
export let initialCorners: Point[] = [];
export let preannotations: Annotation[] = [];
export let confidenceThreshold = 0.4;
export let selectedClass: string | null = null;
export let worker: Worker | null = null;
export let selectedLabel: string | null = null;
export let hiddenAnnotationLabels = new Set<string>();

export function setSelectedLabel(value: string | null) { selectedLabel = value; }
export function setInitialRotation(value: number) { initialRotation = value; }
export function setInitialCorners(value: Point[]) { initialCorners = value; }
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
export function setCurrentImage(value: HTMLImageElement | null) { currentImage = value; }
export function setCurrentImageIndex(value: number) { currentImageIndex = value; }
export function setGridEnabled(value: boolean) { gridEnabled = value; }
export function setCurrentAnnotation(value: DraftAnnotation | null) { currentAnnotation = value; }
export function setIsDragging(value: boolean) { isDragging = value; }
export function setStartX(value: number) { startX = value; }
export function setStartY(value: number) { startY = value; }
export function setSelectedPointIndex(value: number) { selectedPointIndex = value; }
export function setIsRightClickEditing(value: boolean) { isRightClickEditing = value; }
export function setUndoStack(value: Record<string, Annotation[][]>) { undoStack = value; }
export function setIsRotating(value: boolean) { isRotating = value; }
export function setSetupType(value: SetupType | null) { setupType = value; }
export function setThumbnailImages(value: HTMLImageElement[]) { thumbnailImages = value; }
export function setCanvas(value: HTMLCanvasElement | null) { canvas = value; }
export function setCtx(value: CanvasRenderingContext2D | null) { ctx = value; }
export function setViewport(value: Viewport) { viewport = value; }
export function setClipboardImageResolution(value: { width: number; height: number }) {
    clipboardImageResolution = value;
}
export function setClassColors(value: Record<string, string>) { classColors = value; }
export function setSelectedClass(value: string | null) { selectedClass = value; }
export function setPreannotations(value: Annotation[]) { preannotations = value; }
export function setConfidenceThreshold(value: number) { confidenceThreshold = value; }
export function setWorker(value: Worker | null) { worker = value; }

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

export function clearHiddenAnnotationLabels() { hiddenAnnotationLabels = new Set(); }

export function initGlobals(): void {
    const config = readConfig<AppConfig>();
    setupType = config.setupType ?? null;
    classColors = {};

    const classes = config.classes ?? [];
    if (classes.length > 0) setSelectedClass(classes[0]);
    for (const cls of classes) classColors[cls] = getClassColor(cls);

    thumbnailImages = Array.from(
        document.querySelectorAll<HTMLImageElement>('#annotation-view .thumbnail-image img'),
    );
    canvas = requireId<HTMLCanvasElement>('labeling-canvas');
    ctx = canvas.getContext('2d');
    mode = setupType === 'Segmentation' ? 'polygon' : 'rect';
    if (setupType === 'Classification') mode = 'select';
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

/** A stable colour per class name, so the same label looks the same everywhere. */
function getClassColor(className: string): string {
    const hash = [...className].reduce((acc, char) => char.charCodeAt(0) + ((acc << 5) - acc), 0);
    const r = (hash & 0xFF0000) >> 16;
    const g = (hash & 0x00FF00) >> 8;
    const b = hash & 0x0000FF;
    return `rgba(${r}, ${g}, ${b}, 0.95)`;
}

export function setAnnotationCache(newCache: AnnotationCache): void {
    annotationCache = newCache;
}
