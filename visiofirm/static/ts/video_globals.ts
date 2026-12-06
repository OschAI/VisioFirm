import type { Annotation, DraftAnnotation, FrameSummary, Point } from './types.js';

/**
 * Mutable state shared across the video annotation modules.
 *
 * Declared as an interface rather than inferred from the literal below: the
 * modules attach further fields (button handles resolved at startup, drag
 * state) and an inferred type rejects every one of them. Spelling the shape
 * out is also the only record of what this object actually holds.
 */
export interface VideoGlobals {
    hiddenVideo: HTMLVideoElement;
    mode: string;
    gridEnabled: boolean;
    selectedAnnotation: Annotation | null;
    annotations: Annotation[];
    /** One stack of snapshots per frame: undoStack[frame][step]. */
    undoStack: Annotation[][][];
    /** The annotations of each frame, indexed by frame number. */
    annotationMap: Annotation[][];
    currentAnnotation: DraftAnnotation | null;
    viewport: { zoom: number; x: number; y: number; minZoom: number; maxZoom: number };
    /** The off-screen <video> the canvas draws from -- not the API's
     *  VideoSummary, which is `frames` and the sidebar's business. */
    currentVideo: HTMLVideoElement | null;
    currentItem: HTMLElement | null;
    currentVideoId: number | null;
    currentImageKey: string;
    isPlaying: boolean;
    frames: FrameSummary[];
    loop: boolean;

    // --- pointer interaction ---
    isDrawing: boolean;
    isDragging: boolean;
    isTranslating: boolean;
    isPanning: boolean;
    panStart: Point | null;
    mousedownX: number;
    startImgX: number;
    startImgY: number;
    previewPoint: Point | null;
    lastX: number;
    lastY: number;
    copyBuffer: Annotation[] | null;

    selectedClass: string | null;
    selectedPointIndex: number;
    isRightClickEditing: boolean;
    currentFrameIndex: number;
    classToRow: Record<string, number>;
    classColors: Record<string, string>;
    nextRow: number;

    // --- timeline ---
    isSelecting: boolean;
    selectStartX: number;
    selectEndX: number;
    selectedRange: { start: number; end: number } | null;
    lastRightClickTime: number;
    lastRightClickX: number;
    timelineZoom: number;
    timelineOffset: number;
    timelineVerticalOffset: number;
    isTimelineDragging: boolean;
    lastTimelineX: number;
    isSeekingTimeline: boolean;
    seekOnDrag: boolean;
    animationInterval: number | null;

    // --- elements resolved once the DOM is ready ---
    canvas: HTMLCanvasElement | null;
    ctx: CanvasRenderingContext2D | null;
    tlCanvas: HTMLCanvasElement | null;
    tlCtx: CanvasRenderingContext2D | null;
    playhead: HTMLElement | null;
    videoName: HTMLElement | null;
    currentTimeInput: HTMLInputElement | null;
    playPauseBtn: HTMLButtonElement | null;
    firstFrameBtn: HTMLButtonElement | null;
    lastFrameBtn: HTMLButtonElement | null;
    prevFrameBtn: HTMLButtonElement | null;
    nextFrameBtn: HTMLButtonElement | null;
    prevVideoBtn: HTMLButtonElement | null;
    nextVideoBtn: HTMLButtonElement | null;
    loopBtn: HTMLButtonElement | null;
    videoItems: HTMLElement[] | null;
    rectBtn: HTMLButtonElement | null;
    polygonBtn: HTMLButtonElement | null;
    selectBtn: HTMLButtonElement | null;
    gridBtn: HTMLButtonElement | null;
    undoBtn: HTMLButtonElement | null;
    saveBtn: HTMLButtonElement | null;
    deleteBtn: HTMLButtonElement | null;
    duplicateBtn: HTMLButtonElement | null;
    exportBtn: HTMLButtonElement | null;
    trackerBtn: HTMLButtonElement | null;
    zoomInBtn: HTMLButtonElement | null;
    zoomOutBtn: HTMLButtonElement | null;
    resetViewBtn: HTMLButtonElement | null;
    removeSegmentAnnotationsBtn: HTMLButtonElement | null;
    removeSegmentPreannotationsBtn: HTMLButtonElement | null;
    classCells: HTMLElement[] | null;
    frameAnnosCache: Map<number, unknown>;
    fps: number;
}

export const globals: VideoGlobals = {
    hiddenVideo: document.createElement('video'),
    mode: "select",
    gridEnabled: false,
    selectedAnnotation: null,
    annotations: [],
    undoStack: [],
    annotationMap: [],
    currentAnnotation: null,
    viewport: { zoom: 1, x: 0, y: 0, minZoom: 0.5, maxZoom: 4 },
    currentVideo: null, // Will be set later
    currentItem: null,
    currentImageKey: "video",
    isPlaying: false,
    frames: [],
    loop: false,
    isDrawing: false,
    isDragging: false,
    // set while an annotation is being dragged across the canvas
    isTranslating: false,
    lastX: 0,
    lastY: 0,
    selectedClass: null,
    selectedPointIndex: -1,
    isRightClickEditing: false,
    currentFrameIndex: 0,
    classToRow: {},
    nextRow: 0,
    isSelecting: false,
    selectStartX: 0,
    selectEndX: 0,
    selectedRange: null,
    lastRightClickTime: 0,
    lastRightClickX: 0,
    timelineZoom: 1,
    timelineOffset: 0,
    isTimelineDragging: false,
    lastTimelineX: 0,
    isSeekingTimeline: false,
    seekOnDrag: false,
    // DOM elements will be set in main.js
    canvas: null,
    ctx: null,
    tlCanvas: null,
    tlCtx: null,
    playhead: null,
    videoName: null,
    currentTimeInput: null,
    playPauseBtn: null,
    firstFrameBtn: null,
    lastFrameBtn: null,
    prevFrameBtn: null,
    nextFrameBtn: null,
    loopBtn: null,
    videoItems: null,
    rectBtn: null,
    polygonBtn: null,
    classCells: null,
    frameAnnosCache: new Map(),
    fps: 30.0,

    // Set during interaction or once the DOM is ready.
    currentVideoId: null,
    isPanning: false,
    panStart: null,
    mousedownX: 0,
    startImgX: 0,
    startImgY: 0,
    previewPoint: null,
    copyBuffer: null,
    classColors: {},
    timelineVerticalOffset: 0,
    animationInterval: null,
    prevVideoBtn: null,
    nextVideoBtn: null,
    selectBtn: null,
    gridBtn: null,
    undoBtn: null,
    saveBtn: null,
    deleteBtn: null,
    duplicateBtn: null,
    exportBtn: null,
    trackerBtn: null,
    zoomInBtn: null,
    zoomOutBtn: null,
    resetViewBtn: null,
    removeSegmentAnnotationsBtn: null,
    removeSegmentPreannotationsBtn: null,
};

// currentVideo will be set to hiddenVideo in main.js