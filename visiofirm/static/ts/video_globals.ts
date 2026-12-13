import type { Annotation, DraftAnnotation, FrameSummary, Point } from './types.js';

export type EditorMode = 'rect' | 'polygon' | 'select';

/** A span of frames on the timeline, by index into `frames`, both ends included. */
export interface FrameRange {
    start: number;
    end: number;
}

/**
 * Mutable state shared across the video annotation modules.
 *
 * Declared as an interface rather than inferred from the literal below, so
 * the fields set once the DOM is ready keep their element types.
 */
export interface VideoGlobals {
    /** The off-screen <video> the canvas draws from. */
    currentVideo: HTMLVideoElement;
    mode: EditorMode;
    gridEnabled: boolean;
    selectedAnnotation: Annotation | null;
    /** The shown frame's annotations: the same array as `annotationMap[currentFrameIndex]`. */
    annotations: Annotation[];
    /** One stack of snapshots per frame: undoStack[frame][step]. */
    undoStack: Annotation[][][];
    /** The annotations of each frame, indexed like `frames`. */
    annotationMap: Annotation[][];
    /** Frames edited since the last save, by index. */
    dirty: Set<number>;
    currentAnnotation: DraftAnnotation | null;
    viewport: { zoom: number; x: number; y: number; minZoom: number; maxZoom: number };
    currentItem: HTMLElement | null;
    currentVideoId: number | null;
    frames: FrameSummary[];
    fps: number;
    currentFrameIndex: number;

    // --- pointer interaction ---
    isDrawing: boolean;
    isDragging: boolean;
    isTranslating: boolean;
    /** Set once a drag or move actually changed the selected shape. */
    moved: boolean;
    isPanning: boolean;
    panStart: Point | null;
    startImgX: number;
    startImgY: number;
    previewPoint: Point | null;
    lastX: number;
    lastY: number;

    selectedClass: string | null;
    selectedPointIndex: number;
    classColors: Record<string, string>;

    // --- timeline ---
    selectedRange: FrameRange | null;
    timelineZoom: number;
    timelineOffset: number;
    animationInterval: number | null;

    // --- elements resolved once the DOM is ready ---
    canvas: HTMLCanvasElement | null;
    tlCanvas: HTMLCanvasElement | null;
}

export const globals: VideoGlobals = {
    currentVideo: document.createElement('video'),
    mode: 'select',
    gridEnabled: false,
    selectedAnnotation: null,
    annotations: [],
    undoStack: [],
    annotationMap: [],
    dirty: new Set(),
    currentAnnotation: null,
    viewport: { zoom: 1, x: 0, y: 0, minZoom: 0.1, maxZoom: 8 },
    currentItem: null,
    currentVideoId: null,
    frames: [],
    fps: 30,
    currentFrameIndex: 0,
    isDrawing: false,
    isDragging: false,
    isTranslating: false,
    moved: false,
    isPanning: false,
    panStart: null,
    startImgX: 0,
    startImgY: 0,
    previewPoint: null,
    lastX: 0,
    lastY: 0,
    selectedClass: null,
    selectedPointIndex: -1,
    classColors: {},
    selectedRange: null,
    timelineZoom: 1,
    timelineOffset: 0,
    animationInterval: null,
    canvas: null,
    tlCanvas: null,
};
