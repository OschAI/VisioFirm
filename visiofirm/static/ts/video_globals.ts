import type {
    Annotation, ClassSchema, DraftAnnotation, FrameAttributeRange, FrameSummary, Point, ProjectTask, VideoTrack,
} from './types.js';

export type EditorMode = 'rect' | 'polygon' | 'select' | 'keypoints';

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
    /** What undo took back, per frame; a new edit clears it. */
    redoStack: Annotation[][][];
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

    // --- tracks, tasks and attributes ---
    tasks: ProjectTask[];
    tracks: VideoTrack[];
    /** How long a per-frame attribute edit lasts, chosen in the side panel. */
    frameEditScope: FrameAttributeRange;
    /** The editor's callbacks the side panel uses. */
    actions: VideoActions;
    /** Frame indices whose previous poses were drawn as a ghost trail last redraw. */
    ghostTrail: number[];

    // --- elements resolved once the DOM is ready ---
    canvas: HTMLCanvasElement | null;
    tlCanvas: HTMLCanvasElement | null;
}

export interface VideoActions {
    makeKeyframe?: () => void;
    trackSelectedKeypoints?: () => void;
    openTracker?: () => void;
    snapshot?: () => void;
    edited?: () => void;
    draw?: () => void;
    refreshTimeline?: () => void;
    saveFrames?: () => Promise<boolean>;
    /** Show the frame at a frame index. */
    seek?: (index: number) => void;
}

export const globals: VideoGlobals = {
    currentVideo: document.createElement('video'),
    mode: 'select',
    gridEnabled: false,
    selectedAnnotation: null,
    annotations: [],
    undoStack: [],
    redoStack: [],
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
    tasks: [],
    tracks: [],
    frameEditScope: 'next',
    actions: {},
    ghostTrail: [],
    canvas: null,
    tlCanvas: null,
};

interface SelectionListener {
    (value: Annotation | null): void;
}

const selectionListeners: SelectionListener[] = [];

/** Listen for the selected object changing (the side panel does). */
export function onVideoSelection(listener: SelectionListener): void {
    selectionListeners.push(listener);
}

/** Change the selected object and tell the listeners. */
export function selectAnnotation(value: Annotation | null): void {
    globals.selectedAnnotation = value;
    for (const listener of selectionListeners) listener(value);
}

/** The class schema of a video annotation: the active task's (the video editor shows one task). */
export function videoSchema(label: string): ClassSchema | undefined {
    for (const task of globals.tasks) {
        const found = task.class_schemas?.[label];
        if (found) return found;
    }
    return undefined;
}

/** A track by id, when it is loaded. */
export function trackById(trackId: number | null | undefined): VideoTrack | undefined {
    if (trackId == null) return undefined;
    return globals.tracks.find(track => track.id === trackId);
}
