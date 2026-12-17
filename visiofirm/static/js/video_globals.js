export const globals = {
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
const selectionListeners = [];
/** Listen for the selected object changing (the side panel does). */
export function onVideoSelection(listener) {
    selectionListeners.push(listener);
}
/** Change the selected object and tell the listeners. */
export function selectAnnotation(value) {
    globals.selectedAnnotation = value;
    for (const listener of selectionListeners)
        listener(value);
}
/** The class schema of a video annotation: the active task's (the video editor shows one task). */
export function videoSchema(label) {
    for (const task of globals.tasks) {
        const found = task.class_schemas?.[label];
        if (found)
            return found;
    }
    return undefined;
}
/** A track by id, when it is loaded. */
export function trackById(trackId) {
    if (trackId == null)
        return undefined;
    return globals.tracks.find(track => track.id === trackId);
}
//# sourceMappingURL=video_globals.js.map