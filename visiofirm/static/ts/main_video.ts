import { byId, h, plural, query, queryAll, readConfig, requireId } from './dom.js';
import type {
    Annotation, AppConfig, Keypoint, Point, TrackingOptions, TrackMethod, TrackSeed,
} from './types.js';
import { api } from './api.js';
import { downloadInTray } from './downloads.js';
import { initEditorSaves, retryable, setEdits, showSavesOf, trackSave } from './editorSaves.js';
import { vfConfirm } from './ui/dialog.js';
import { initSelects } from './ui/select.js';
import { initSteppers, setStepper } from './ui/stepper.js';
import { followJob, notify, notifyError, reattachJobs, type JobView } from './ui/tray.js';
import { globals, selectAnnotation, videoSchema } from './video_globals.js';
import type { EditorMode } from './video_globals.js';
import { inkOn } from './color.js';
import { classColour, drawLabelTag, getResolvedAnnotationStyle, setCurrentStyleConfig } from './annotationStyles.js';
import { deleteConfirmed, mountDisplayPopover, onPreferencesChange, preferences } from './preferences.js';
import { initShortcutsHelp, refreshShortcutsHelp, toggleShortcutsHelp } from './shortcutsHelp.js';
import { initActions, isPressable, type Handler, type Handlers, type KeyLayer } from './actions.js';
import { ClassKeys } from './classKeys.js';
import { initGuide, offerGuide, openGuide } from './guide.js';
import { keyCaps } from './ui/keyCaps.js';
import { showOverflow, showPicked } from './ui/overflow.js';
import { openPalette, type Command } from './palette.js';
import { frameObject } from './annotationBounds.js';
import {
    attributeModeKeys, attributesOnFrame, attributesOnResize, hasObjects, initVideoAttributes, toggleAttributeMode,
} from './videoAttributes.js';
import { annotationTypeUI } from './annotypes/registry.js';
import { toCanvasCoords, deepCopy } from './video_utils.js';
import {
    drawTimeline,
    resizeTimelineCanvas,
    setupTimelineEventListeners,
    updatePlayhead,
    canZoomTimelineIn, canZoomTimelineOut, zoomTimeline,
} from './timeline_helpers.js';
import { setupAnnotationInteractions } from './videoAnnotationInteraction.js';
import { bindLabelSearch } from './labelSearch.js';
import {
    initVideoKeypoints, isPlacingKeypoints, resetVideoKeypoints, skipKeypoint, toggleOccluded,
    updateVideoKeypointsHint, videoKeypointsKeys,
} from './videoKeypoints.js';
import { ensureTrack } from './videoTracks.js';
import { attributesOf, initVideoPanel, renderVideoPanel, setAttribute } from './videoPanel.js';
import { fieldKeys } from './fieldPanel.js';
import { hotkeyOf, nextValue } from './fields/index.js';
import {
    clearTimelineSelection, deleteSelectedTimelineItem, finishSegmentHold, flushVideoTimeline,
    canJumpTimeline, initTimelineItems, jumpTimeline, loadVideoTimeline, markEvent, saveVideoResponse, startSegmentHold,
    timelineSelection, timelineStore, timelineTasks, validateVideoResponse,
} from './timelineItems.js';


const config = readConfig<AppConfig>();
const { projectName, classes } = config;
// A video project has the one task: boxes, outlines or a skeleton, tracked from frame to frame.
const taskType = config.tasks[0]?.type ?? 'box';
const outlines = annotationTypeUI(taskType).shape === 'polygon';
const keypointsTask = taskType === 'keypoints';
globals.tasks = config.tasks ?? [];
const video = globals.currentVideo;

const canvas = requireId<HTMLCanvasElement>('video-canvas');
const ctx = canvas.getContext('2d');
globals.canvas = canvas;
globals.tlCanvas = requireId<HTMLCanvasElement>('timeline-canvas');
const stage = canvas.parentElement ?? canvas;
// In the page, not detached: a video that is never composited presents no
// frames, and requestVideoFrameCallback would never fire.
video.className = 'vv-source';
video.muted = true;
video.playsInline = true;
video.preload = 'auto';
stage.append(video);
/**
 * The last frame the video decoded. The canvas draws from this copy, not the
 * video: while a seek decodes, a video draws nothing, and the canvas would
 * flash blank between frames.
 */
const frameBuffer = document.createElement('canvas');
const frameBufferCtx = frameBuffer.getContext('2d');
const videoItems = queryAll('.video-item');
const classCells = queryAll('.classes-bottom .class-tag');
const playButton = requireId<HTMLButtonElement>('play-pause');
const loopButton = requireId<HTMLButtonElement>('loop-btn');
const frameInput = requireId<HTMLInputElement>('frame-input');
const rangeLabel = requireId('range-label');
const trackerModal = requireId('tracker-modal');
const startTracking = requireId<HTMLButtonElement>('start-tracking');
const closeTracking = requireId<HTMLButtonElement>('cancel-tracking');
initSelects();
initSteppers();
for (const strip of ['.canvas-controls', '.classes-bottom']) showOverflow(query(strip));

/** Frame number to index into `globals.frames`. */
let indexOfFrame = new Map<number, number>();
/**
 * When the first frame is presented. Not always zero: an H.264 stream with
 * B-frames commonly starts a frame or two in, and every frame number would
 * otherwise be off by that much.
 */
let startTime = 0;
let measureStart: ((mediaTime: number) => void) | null = null;
let trackingOptions: TrackingOptions | null = null;
let copyBuffer: Annotation | null = null;

/** What to expect of each OpenCV tracker, measured on a car growing as it nears. */
const TRACKER_NOTES: Record<string, string> = {
    csrt: 'accurate, follows scale',
    medianflow: 'smooth motion, follows scale',
    kcf: 'fast, fixed size',
    mil: 'fixed size',
    mosse: 'fastest, fixed size',
    boosting: 'fixed size',
    tld: 're-finds lost objects, jittery',
};

function openModal(modal: HTMLElement, open: boolean): void {
    modal.classList.toggle('is-open', open);
}

// ------------------------------------------------------------------ labels

setCurrentStyleConfig(config.annotationStyleConfig, classes);
globals.classColors = Object.fromEntries(classes.map(cls => [cls, classColour(cls)]));
mountDisplayPopover();

function selectClass(tag: HTMLElement | null): void {
    const selecting = tag !== null && !tag.classList.contains('selected');
    classCells.forEach(other => other.classList.toggle('selected', selecting && other === tag));
    globals.selectedClass = selecting && tag ? tag.dataset.class ?? null : null;
    if (selecting) showPicked(query('.classes-bottom'));
}

const classKeys = new ClassKeys(classes, config.tasks.find(task => task.key === config.classTask)?.class_schemas);

classCells.forEach(tag => {
    const combo = classKeys.keyFor(tag.dataset.class ?? '');
    if (combo) query('.class-tag-label', tag).append(' ', keyCaps(combo, { hidden: true }));
    const color = globals.classColors[tag.dataset.class ?? ''] || '#cccccc';
    tag.style.setProperty('--class-colour', color);
    tag.style.setProperty('--class-ink', inkOn(color));
    tag.addEventListener('click', () => selectClass(tag));
});
bindLabelSearch(requireId<HTMLInputElement>('class-search-input'), () => classCells, tag => {
    if (!tag.classList.contains('selected')) selectClass(tag);
});

// ------------------------------------------------------------ editing state

function isKeyframe(index: number): boolean {
    return (globals.annotationMap[index] ?? []).some(a => !a.isPreannotation);
}

const videoKey = (videoId: number): string => `video:${videoId}`;

/**
 * One save of a frame: each object, and a copy of it as it was then. The copy
 * is what is sent; the object takes the track the save gives it, and is what
 * the frame shows should its video be opened again before the save is through.
 */
type FrameSave = Array<{ object: Annotation; copy: Annotation }>;

/** Each video's frames the server lacks, by frame number, with the last save made of each: it stays until that very save is through. */
const unsent = new Map<number, Map<number, FrameSave>>();
/** Counts the edits of the open video, and per frame index, the count at its last one. */
let edits = 0;
let lastEdit: number[] = [];

/** The save chip counts a video's frames the server lacks: edited since the last save, or still being sent. */
function showSaveState(videoId = globals.currentVideoId): void {
    if (videoId === null) return;
    const frames = new Set(unsent.get(videoId)?.keys());
    if (videoId === globals.currentVideoId) for (const index of globals.dirty) frames.add(frameNumber(index));
    setEdits(videoKey(videoId), frames.size);
}

/** The shown frame changed: keep it, mark it for saving, redraw the timeline. */
function edited(): void {
    globals.annotationMap[globals.currentFrameIndex] = globals.annotations;
    globals.dirty.add(globals.currentFrameIndex);
    lastEdit[globals.currentFrameIndex] = ++edits;
    showSaveState();
    drawTimeline();
    renderVideoPanel();
}

function pushToUndoStack(): void {
    (globals.undoStack[globals.currentFrameIndex] ??= []).push(deepCopy(globals.annotations));
    delete globals.redoStack[globals.currentFrameIndex];
}

/** Take the shown frame's last state from one stack, and leave what it was on the other. */
function swap(from: Annotation[][][], to: Annotation[][][]): void {
    const state = from[globals.currentFrameIndex]?.pop();
    if (!state) return;
    (to[globals.currentFrameIndex] ??= []).push(deepCopy(globals.annotations));
    globals.annotations = state;
    selectAnnotation(null);
    edited();
    drawImage();
}

const undo = (): void => swap(globals.undoStack, globals.redoStack);
const redo = (): void => swap(globals.redoStack, globals.undoStack);

async function deleteSelected(): Promise<void> {
    const selected = globals.selectedAnnotation;
    if (!selected || !globals.annotations.includes(selected) || !(await deleteConfirmed(selected.label))) return;
    if (!globals.annotations.includes(selected)) return;
    pushToUndoStack();
    globals.annotations.splice(globals.annotations.indexOf(selected), 1);
    selectAnnotation(null);
    edited();
    drawImage();
}

function addCopy(annotation: Annotation): void {
    pushToUndoStack();
    const copy = deepCopy(annotation);
    copy.isPreannotation = false;
    delete copy.confidence;
    delete copy.origin;
    delete copy.track_id;
    globals.annotations.push(copy);
    selectAnnotation(copy);
    edited();
    drawImage();
}

function duplicateSelected(): void {
    if (globals.selectedAnnotation) addCopy(globals.selectedAnnotation);
}

function setMode(mode: EditorMode): void {
    if (globals.currentAnnotation?.type === 'polygon' && !globals.currentAnnotation.closed) {
        globals.currentAnnotation = null;
        globals.previewPoint = null;
    }
    if (mode !== 'keypoints' && globals.currentAnnotation?.type === 'keypoints') {
        resetVideoKeypoints(true);
    }
    globals.mode = mode;
    byId('rect-mode')?.classList.toggle('active', mode === 'rect');
    byId('polygon-mode')?.classList.toggle('active', mode === 'polygon');
    byId('keypoints-mode')?.classList.toggle('active', mode === 'keypoints');
    byId('select-mode')?.classList.toggle('active', mode === 'select');
    updateVideoKeypointsHint();
    drawImage();
}

function setGridEnabled(enabled: boolean): void {
    globals.gridEnabled = enabled;
    byId('grid-btn')?.classList.toggle('active', enabled);
    drawImage();
}

/** End the outline being drawn: from three points on it becomes an annotation. */
function commitPolygon(): void {
    const drawn = globals.currentAnnotation;
    globals.currentAnnotation = null;
    globals.previewPoint = null;
    if (drawn && drawn.points.length > 2) {
        pushToUndoStack();
        drawn.closed = true;
        globals.annotations.push(drawn);
        edited();
    }
    drawImage();
}

// ------------------------------------------------------------------- canvas

function resizeCanvas(): void {
    canvas.width = stage.clientWidth;
    canvas.height = stage.clientHeight;
    drawImage();
}

/** The zoom that shows the whole frame, clear of the tool rail on the right. */
function fitZoom(): number {
    const margin = 24;
    const rail = 64;
    return Math.min(
        (canvas.width - margin * 2 - rail * 2) / video.videoWidth, (canvas.height - margin * 2) / video.videoHeight);
}

function resetView(): void {
    if (!video.videoWidth) return;
    globals.viewport.zoom = fitZoom();
    clampView();
    drawImage();
}

/** Centre the frame when it is smaller than the canvas; keep it on screen when larger. */
function clampView(): void {
    const { zoom } = globals.viewport;
    const scaledW = video.videoWidth * zoom;
    const scaledH = video.videoHeight * zoom;
    globals.viewport.x = scaledW <= canvas.width
        ? (canvas.width - scaledW) / 2
        : Math.min(0, Math.max(canvas.width - scaledW, globals.viewport.x));
    globals.viewport.y = scaledH <= canvas.height
        ? (canvas.height - scaledH) / 2
        : Math.min(0, Math.max(canvas.height - scaledH, globals.viewport.y));
}

function zoomBy(factor: number): void {
    const { viewport } = globals;
    viewport.zoom = Math.max(viewport.minZoom, Math.min(viewport.maxZoom, viewport.zoom * factor));
    clampView();
    drawImage();
}

function drawGrid(context: CanvasRenderingContext2D): void {
    const { x, y, zoom } = globals.viewport;
    const step = Math.max(10, Math.round(40 / zoom));
    context.strokeStyle = 'rgba(15, 23, 42, .15)';
    context.lineWidth = 1;
    context.beginPath();
    for (let gx = step; gx < video.videoWidth; gx += step) {
        context.moveTo(x + gx * zoom, y);
        context.lineTo(x + gx * zoom, y + video.videoHeight * zoom);
    }
    for (let gy = step; gy < video.videoHeight; gy += step) {
        context.moveTo(x, y + gy * zoom);
        context.lineTo(x + video.videoWidth * zoom, y + gy * zoom);
    }
    context.stroke();
}

function tracePolygon(context: CanvasRenderingContext2D, points: Point[]): Point {
    const first = toCanvasCoords(points[0].x, points[0].y, globals.viewport);
    context.beginPath();
    context.moveTo(first.x, first.y);
    for (const point of points.slice(1)) {
        const p = toCanvasCoords(point.x, point.y, globals.viewport);
        context.lineTo(p.x, p.y);
    }
    return first;
}

function drawHandles(context: CanvasRenderingContext2D, anno: Annotation): void {
    const { x: vx, y: vy, zoom } = globals.viewport;
    if (anno.type === 'keypoints' && anno.keypoints) {
        anno.keypoints.forEach(([x, y, v], index) => {
            if (v === 0) return;
            const p = toCanvasCoords(x, y, globals.viewport);
            context.beginPath();
            context.arc(p.x, p.y, preferences.handle_size + (index === globals.selectedPointIndex ? 2 : 0), 0, 2 * Math.PI);
            context.fillStyle = '#fff';
            context.fill();
            context.strokeStyle = '#2563eb';
            context.lineWidth = 1.5;
            context.stroke();
        });
        return;
    }
    const points: Point[] = anno.type === 'rect'
        ? (() => {
            const x = vx + (anno.x ?? 0) * zoom;
            const y = vy + (anno.y ?? 0) * zoom;
            const w = (anno.width ?? 0) * zoom;
            const h = (anno.height ?? 0) * zoom;
            return [{ x, y }, { x: x + w, y }, { x, y: y + h }, { x: x + w, y: y + h }];
        })()
        : (anno.points ?? []).map(p => toCanvasCoords(p.x, p.y, globals.viewport));
    context.fillStyle = '#fff';
    context.strokeStyle = '#2563eb';
    context.lineWidth = 1.5;
    points.forEach((p, i) => {
        context.beginPath();
        context.arc(p.x, p.y, preferences.handle_size + (i === globals.selectedPointIndex && anno.type === 'polygon' ? 2 : 0), 0, 2 * Math.PI);
        context.fill();
        context.stroke();
    });
}

function trackNumber(annotation: Annotation): number | null {
    if (annotation.track_id == null) return null;
    const siblings = globals.tracks.filter(track => track.label === annotation.label);
    const at = siblings.findIndex(track => track.id === annotation.track_id);
    return at >= 0 ? at + 1 : null;
}

/** Draw one pose: skeleton edges, then joints (solid keyframed, hollow interpolated/tracked). */
function drawKeypointsShape(
    context: CanvasRenderingContext2D,
    annotation: Annotation,
    options: { solid: boolean; alpha: number; ghost?: boolean },
): void {
    if (!annotation.keypoints?.length) return;
    const { x: vx, y: vy, zoom } = globals.viewport;
    const schema = videoSchema(annotation.label);
    const skeleton = schema?.skeleton ?? null;
    const colour = globals.classColors[annotation.label] || '#2563eb';
    const { alpha, solid, ghost = false } = options;
    context.save();
    if (!ghost && annotation.x !== undefined && annotation.y !== undefined
        && annotation.width !== undefined && annotation.height !== undefined
        && annotation.width > 0 && annotation.height > 0) {
        context.save();
        context.setLineDash([4, 4]);
        context.globalAlpha = 0.45 * alpha;
        context.strokeStyle = colour;
        context.lineWidth = 1;
        context.strokeRect(vx + annotation.x * zoom, vy + annotation.y * zoom,
            annotation.width * zoom, annotation.height * zoom);
        context.restore();
    }
    if (skeleton) {
        context.globalAlpha = alpha * (ghost ? 0.7 : 0.9);
        context.strokeStyle = colour;
        context.lineWidth = ghost ? 1 : 1.8;
        context.lineJoin = 'round';
        context.lineCap = 'round';
        context.beginPath();
        for (const [a, b] of skeleton.edges) {
            const pa = annotation.keypoints[a];
            const pb = annotation.keypoints[b];
            if (!pa || !pb || pa[2] === 0 || pb[2] === 0) continue;
            context.moveTo(vx + pa[0] * zoom, vy + pa[1] * zoom);
            context.lineTo(vx + pb[0] * zoom, vy + pb[1] * zoom);
        }
        context.stroke();
    }
    annotation.keypoints.forEach(([x, y, v], index) => {
        if (v === 0) return;
        const px = vx + x * zoom;
        const py = vy + y * zoom;
        const jointColour = skeleton?.points[index]?.color ?? skeleton?.colors?.[index] ?? colour;
        context.save();
        context.globalAlpha = alpha;
        context.beginPath();
        context.arc(px, py, ghost ? 2.4 : 4, 0, Math.PI * 2);
        if (ghost) {
            context.fillStyle = jointColour;
            context.fill();
        } else if (solid && !annotation.isPreannotation) {
            if (v === 1) {
                context.fillStyle = 'rgba(255, 255, 255, 0.92)';
                context.fill();
                context.setLineDash([2, 2]);
                context.lineWidth = 2;
                context.strokeStyle = jointColour;
                context.stroke();
                context.setLineDash([]);
                context.beginPath();
                context.arc(px, py, 1.4, 0, Math.PI * 2);
                context.fillStyle = jointColour;
                context.fill();
            } else {
                context.fillStyle = jointColour;
                context.fill();
                context.lineWidth = 1.5;
                context.strokeStyle = '#ffffff';
                context.stroke();
            }
        } else {
            // Interpolated or tracked points are hollow; occlusion is a dashed ring.
            context.fillStyle = 'rgba(255, 255, 255, 0.9)';
            context.fill();
            context.setLineDash(v === 1 ? [2, 2] : []);
            context.lineWidth = 2;
            context.strokeStyle = jointColour;
            context.stroke();
        }
        context.restore();
    });
    context.restore();
}

/** A label tag whose text names the track, in the class's colour. */
function drawTrackTag(context: CanvasRenderingContext2D, text: string, colour: string, x: number, y: number): void {
    const size = preferences.label_font_size;
    const padding = Math.round(size * 0.35);
    context.save();
    context.setLineDash([]);
    context.font = `600 ${size}px Inter, system-ui, sans-serif`;
    const width = context.measureText(text).width + padding * 2;
    const height = size + padding * 2;
    const top = y - height < 0 ? y : y - height;
    context.fillStyle = colour;
    context.fillRect(x, top, width, height);
    context.fillStyle = inkOn(colour);
    context.textBaseline = 'middle';
    context.fillText(text, x + padding, top + height / 2);
    context.restore();
}

function drawGhostTrail(context: CanvasRenderingContext2D): void {
    globals.ghostTrail = [];
    const selected = globals.selectedAnnotation;
    if (!selected || selected.type !== 'keypoints') return;
    for (let back = Math.min(6, globals.currentFrameIndex); back >= 1; back--) {
        const index = globals.currentFrameIndex - back;
        const ghost = (globals.annotationMap[index] ?? []).find(annotation => (
            annotation.type === 'keypoints'
            && (selected.track_id != null
                ? annotation.track_id === selected.track_id
                : annotation.label === selected.label)
        ));
        if (!ghost) continue;
        globals.ghostTrail.push(index);
        drawKeypointsShape(context, ghost, {
            solid: !ghost.isPreannotation,
            alpha: 0.24 * (1 - back / 8),
            ghost: true,
        });
    }
}

/** Keep the frame the video shows now, unless it is between two frames. */
function captureFrame(): void {
    if (!frameBufferCtx || video.seeking || video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) return;
    if (frameBuffer.width !== video.videoWidth || frameBuffer.height !== video.videoHeight) {
        frameBuffer.width = video.videoWidth;
        frameBuffer.height = video.videoHeight;
    }
    frameBufferCtx.drawImage(video, 0, 0);
}

function drawImage(): void {
    if (!ctx) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (!video.videoWidth) return;
    clampView();
    const { x: vx, y: vy, zoom } = globals.viewport;
    ctx.drawImage(frameBuffer, vx, vy, video.videoWidth * zoom, video.videoHeight * zoom);
    if (globals.gridEnabled) drawGrid(ctx);

    drawGhostTrail(ctx);

    // The project's layout with the person's display preferences on top;
    // tracked and interpolated shapes are proposals, so they draw hollow/dashed.
    const selected = globals.selectedAnnotation;
    for (const a of globals.annotations) {
        const style = getResolvedAnnotationStyle(a, {
            selected: a === selected,
            dimmed: preferences.dim_unselected && selected !== null && a !== selected,
        });
        if (a.type === 'keypoints' && a.keypoints?.length) {
            drawKeypointsShape(ctx, a, { solid: !a.isPreannotation, alpha: style.alpha });
            const placed = a.keypoints.filter(([, , v]) => v > 0);
            if (placed.length && preferences.show_labels) {
                const firstX = Math.min(...placed.map(([x]) => x));
                const firstY = Math.min(...placed.map(([, y]) => y));
                const at = toCanvasCoords(firstX, firstY, globals.viewport);
                const number = trackNumber(a);
                const text = `${a.label}${number ? ` #${number}` : ''}${a.track_id != null ? ' · track' : ''}`;
                drawTrackTag(ctx, text, globals.classColors[a.label] || '#2563eb', at.x, at.y);
            }
            continue;
        }
        ctx.save();
        ctx.globalAlpha = style.alpha;
        ctx.fillStyle = style.fillColor;
        ctx.strokeStyle = style.strokeColor;
        ctx.lineWidth = style.strokeWidth;
        ctx.setLineDash(style.dash);
        const filled = style.renderMode !== 'outline';
        const outlined = style.renderMode !== 'fill';
        let corner: Point | null = null;
        if (a.type === 'rect') {
            corner = { x: vx + (a.x ?? 0) * zoom, y: vy + (a.y ?? 0) * zoom };
            const w = (a.width ?? 0) * zoom;
            const h = (a.height ?? 0) * zoom;
            if (filled) ctx.fillRect(corner.x, corner.y, w, h);
            if (outlined) ctx.strokeRect(corner.x, corner.y, w, h);
        } else if (a.type === 'polygon' && a.points?.length) {
            corner = tracePolygon(ctx, a.points);
            ctx.closePath();
            if (filled) ctx.fill();
            if (outlined) ctx.stroke();
        }
        ctx.restore();
        if (corner && preferences.show_labels) drawLabelTag(ctx, a, corner.x, corner.y);
    }

    const draft = globals.currentAnnotation;
    if (draft?.type === 'polygon' && !draft.closed && draft.points?.length) {
        const colour = globals.classColors[draft.label] || '#cccccc';
        ctx.strokeStyle = colour;
        ctx.fillStyle = colour;
        ctx.lineWidth = 2;
        tracePolygon(ctx, draft.points);
        if (globals.previewPoint) {
            const p = toCanvasCoords(globals.previewPoint.x, globals.previewPoint.y, globals.viewport);
            ctx.lineTo(p.x, p.y);
        }
        ctx.stroke();
        drawHandles(ctx, draft);
    } else if (draft?.type === 'keypoints' && draft.keypoints?.length) {
        drawKeypointsShape(ctx, draft as Annotation, { solid: true, alpha: 1 });
        drawHandles(ctx, draft as Annotation);
    }
    if (selected) drawHandles(ctx, selected);
}

setupAnnotationInteractions({ draw: drawImage, snapshot: pushToUndoStack, clampView, edited, commitPolygon });
onPreferencesChange(drawImage);
new ResizeObserver(() => {
    resizeCanvas();
    resetView();
    attributesOnResize();
    resizeTimelineCanvas();
}).observe(stage);

// Drawing on the frame stops playback; Shift and drag pans it (see panning.ts).
canvas.addEventListener('mousedown', pause);

// ------------------------------------------------------------------- player

function frameNumber(index: number): number {
    return globals.frames[index]?.frame_number ?? 0;
}

/** The frame a presentation time belongs to; a frame spans [n/fps, (n+1)/fps). */
function indexAtTime(seconds: number): number {
    const index = indexOfFrame.get(Math.floor((seconds - startTime) * globals.fps + 1e-3));
    return index ?? (seconds <= startTime ? 0 : globals.frames.length - 1);
}

function clockText(seconds: number): string {
    const minutes = Math.floor(seconds / 60);
    return `${String(minutes).padStart(2, '0')}:${(seconds - minutes * 60).toFixed(2).padStart(5, '0')}`;
}

function updateClock(): void {
    if (document.activeElement !== frameInput) setStepper(frameInput, frameNumber(globals.currentFrameIndex));
    const seconds = frameNumber(globals.currentFrameIndex) / globals.fps;
    requireId('current-time').textContent = `${clockText(seconds)} / ${clockText(video.duration || 0)}`;
}

/** Make the frame at `index` the one being edited and shown in the controls. */
function showFrame(index: number): void {
    if (index === globals.currentFrameIndex && globals.annotations === globals.annotationMap[index]) return;
    globals.currentFrameIndex = index;
    globals.annotations = globals.annotationMap[index] ?? [];
    globals.annotationMap[index] = globals.annotations;
    selectAnnotation(null);
    if (globals.currentAnnotation?.type === 'keypoints') resetVideoKeypoints(true);
    else globals.currentAnnotation = null;
    updateClock();
    updatePlayhead();
    updateVideoKeypointsHint();
    renderVideoPanel();
    if (video.paused) attributesOnFrame();
}

/** A seek asked for while another decodes: only the latest is kept. */
let pendingSeek: { time: number; fast: boolean } | null = null;

/**
 * One seek at a time, so a drag across the timeline shows frames as fast as
 * they decode instead of restarting the decoder on every mouse move. `fast`
 * lands on the nearest keyframe where the browser offers it (not Chromium).
 */
function seekVideo(time: number, fast: boolean): void {
    if (video.seeking) {
        pendingSeek = { time, fast };
    } else if (!fast && video.currentTime === time) {
        drawImage();
    } else if (fast && typeof video.fastSeek === 'function') {
        video.fastSeek(time);
    } else {
        video.currentTime = time;
    }
}

video.addEventListener('seeked', () => {
    captureFrame();
    drawImage();
    const next = pendingSeek;
    pendingSeek = null;
    if (next) seekVideo(next.time, next.fast);
});

/**
 * Go to a frame. The video seeks to the middle of the frame's interval, so
 * the decoder lands on exactly that frame rather than on whichever side of a
 * boundary rounding favours. The canvas keeps the previous frame until the
 * new one has decoded.
 */
function seek(index: number, fast = false): void {
    if (!globals.frames.length) return;
    const target = Math.max(0, Math.min(globals.frames.length - 1, index));
    showFrame(target);
    const time = startTime + (frameNumber(target) + 0.5) / globals.fps;
    seekVideo(Math.min(time, Math.max(0, (video.duration || time) - 1e-3)), fast);
}

/**
 * Called for every frame the video presents. While playing, the presented
 * frame decides which annotations show; while paused, seek() already chose
 * the frame, and a late callback from an earlier seek must not overrule it.
 */
function onVideoFrame(_now: number, meta: VideoFrameCallbackMetadata): void {
    video.requestVideoFrameCallback(onVideoFrame);
    if (measureStart) {
        measureStart(meta.mediaTime);
        measureStart = null;
        return;
    }
    if (!video.paused) {
        const index = indexAtTime(meta.mediaTime);
        const range = globals.selectedRange;
        const looping = loopButton.getAttribute('aria-pressed') === 'true';
        if (looping && range && (index > range.end || index < range.start)) seek(range.start);
        else showFrame(index);
    }
    captureFrame();
    drawImage();
}
video.requestVideoFrameCallback(onVideoFrame);

function play(): void {
    if (globals.frames.length) void video.play();
}

/** Stop on a whole frame, so the boxes shown are the ones for the picture shown. */
function pause(): void {
    if (video.paused) return;
    video.pause();
    seek(globals.currentFrameIndex);
}

function setPlayingState(): void {
    const playing = !video.paused;
    playButton.setAttribute('aria-pressed', String(playing));
    playButton.innerHTML = `<i class="fas fa-${playing ? 'pause' : 'play'}" aria-hidden="true"></i>`;
}
video.addEventListener('play', setPlayingState);
video.addEventListener('pause', setPlayingState);

function setLoop(on: boolean): void {
    loopButton.setAttribute('aria-pressed', String(on));
    // The element loops the whole clip; a range loops in onVideoFrame.
    video.loop = on;
}

function stepKeyframe(direction: 1 | -1): void {
    for (let i = globals.currentFrameIndex + direction; i >= 0 && i < globals.frames.length; i += direction) {
        if (isKeyframe(i)) {
            seek(i);
            return;
        }
    }
    notify({ tone: 'info', title: direction > 0 ? 'No keyframe after this frame' : 'No keyframe before this frame' });
}

playButton.addEventListener('click', () => (video.paused ? play() : pause()));
loopButton.addEventListener('click', () => setLoop(loopButton.getAttribute('aria-pressed') !== 'true'));
requireId('first-frame').addEventListener('click', () => { pause(); seek(0); });
requireId('last-frame').addEventListener('click', () => { pause(); seek(globals.frames.length - 1); });
requireId('prev-frame').addEventListener('click', () => { pause(); seek(globals.currentFrameIndex - 1); });
requireId('next-frame').addEventListener('click', () => { pause(); seek(globals.currentFrameIndex + 1); });
requireId('prev-keyframe').addEventListener('click', () => { pause(); stepKeyframe(-1); });
requireId('next-keyframe').addEventListener('click', () => { pause(); stepKeyframe(1); });
const rate = requireId<HTMLSelectElement>('playback-rate');
rate.addEventListener('change', () => { video.playbackRate = Number(rate.value); });
frameInput.addEventListener('change', () => {
    pause();
    const index = indexOfFrame.get(Number(frameInput.value));
    if (index !== undefined) seek(index);
    else updateClock();
});
frameInput.addEventListener('keydown', e => { if (e.key === 'Enter') frameInput.blur(); });

// -------------------------------------------------------------------- range

function describeRange(): void {
    const range = globals.selectedRange;
    rangeLabel.textContent = range
        ? `Frames ${frameNumber(range.start)}–${frameNumber(range.end)}`
        : 'No range';
    drawTimeline();
}

/** Start or end the range on the shown frame; the other end stays, or runs to the video's edge. */
function markRange(edge: 'start' | 'end'): void {
    const here = globals.currentFrameIndex;
    const range = globals.selectedRange;
    globals.selectedRange = edge === 'start'
        ? { start: here, end: Math.max(here, range?.end ?? globals.frames.length - 1) }
        : { start: Math.min(here, range?.start ?? 0), end: here };
    describeRange();
}

setupTimelineEventListeners({
    seek: (index, scrubbing) => { pause(); seek(index, scrubbing); },
    rangeChanged: describeRange,
    attributeMoved: (change) => { void moveAttributeBoundary(change); },
});

/** Move a per-frame attribute boundary on a track: rewrite the frames it now covers. */
async function moveAttributeBoundary(change: {
    trackId: number; key: string; value: unknown; previousValue: unknown;
    fromFrame: number; oldFrame: number;
}): Promise<void> {
    try {
        if (!(await saveFrames())) return;
        if (change.fromFrame > change.oldFrame) {
            // Moving later: the old value must fill the gap up to the new boundary first.
            await api.videos.setTrackAttribute(
                projectName, change.trackId, change.key, change.previousValue, change.oldFrame, 'next',
            );
        }
        await api.videos.setTrackAttribute(
            projectName, change.trackId, change.key, change.value, change.fromFrame, 'next',
        );
        await reloadAnnotations();
        globals.actions.draw?.();
        globals.actions.refreshTimeline?.();
        notify({ tone: 'ok', title: `Attribute ${change.key} now starts at frame ${change.fromFrame}` });
    } catch (e) {
        notifyError('Could not move the attribute change', e);
        drawTimeline();
    }
}
requireId('mark-in').addEventListener('click', () => markRange('start'));
requireId('mark-out').addEventListener('click', () => markRange('end'));
function clearRange(): void {
    globals.selectedRange = null;
    describeRange();
}
requireId('clear-range').addEventListener('click', clearRange);
requireId('tl-zoom-in').addEventListener('click', () => zoomTimeline(1.5));
requireId('tl-zoom-out').addEventListener('click', () => zoomTimeline(1 / 1.5));

async function removeInRange(predictions: boolean): Promise<void> {
    const range = globals.selectedRange;
    const videoId = globals.currentVideoId;
    if (!range || videoId === null) {
        notify({ tone: 'warn', title: 'Select a range on the timeline first', body: 'Shift-drag across it, or use In and Out.' });
        return;
    }
    // Of the video asked about, whichever is open once the answer and the save are in.
    const [first, last] = [frameNumber(range.start), frameNumber(range.end)];
    const what = predictions ? 'tracked boxes and predictions' : 'annotations';
    const span = `frames ${first}–${last}`;
    const confirmed = await vfConfirm({
        title: `Delete every ${what} on ${span}?`,
        body: 'Undo cannot bring them back.',
        confirm: 'Delete',
        danger: true,
    });
    if (!confirmed || !(await saveFrames())) return;
    try {
        await api.annotations.deleteRange(projectName, {
            video_id: videoId,
            start_frame: first,
            end_frame: last,
            predictions,
        });
        await reloadAnnotations();
        notify({ tone: 'ok', title: `Deleted the ${what} on ${span}` });
    } catch (e) {
        notifyError('Could not delete', e);
    }
}
requireId('remove-segment-annotations').addEventListener('click', () => void removeInRange(false));
requireId('remove-segment-preannotations').addEventListener('click', () => void removeInRange(true));

// ---------------------------------------------------------- loading a video

async function thumbnail(img: HTMLImageElement): Promise<void> {
    const probe = document.createElement('video');
    probe.muted = true;
    probe.preload = 'auto';
    probe.src = img.dataset.videoUrl ?? '';
    await new Promise<void>((resolve, reject) => {
        probe.addEventListener('loadeddata', () => resolve(), { once: true });
        probe.addEventListener('error', () => reject(new Error('unreadable')), { once: true });
    });
    const shot = document.createElement('canvas');
    shot.width = 128;
    shot.height = Math.round((128 * probe.videoHeight) / Math.max(1, probe.videoWidth));
    shot.getContext('2d')?.drawImage(probe, 0, 0, shot.width, shot.height);
    img.src = shot.toDataURL('image/jpeg', 0.8);
    probe.removeAttribute('src');
}

/**
 * Read the open video's annotations again. What the person did is newer than
 * the answer and stays: frames edited and not saved, frames whose save was on
 * its way when this asked, and frames edited since, saved or not.
 */
async function reloadAnnotations(): Promise<void> {
    const videoId = globals.currentVideoId;
    if (videoId === null) return;
    const waiting = new Map(unsent.get(videoId));
    const asked = edits;
    const [byFrame, tracks] = await Promise.all([
        api.videos.annotations(projectName, videoId), api.videos.tracks(projectName, videoId),
    ]);
    // Another video was opened meanwhile: the answer is not about its frames.
    if (globals.currentVideoId !== videoId) return;
    globals.tracks = tracks;
    const inHand = globals.isDrawing || globals.isDragging || globals.isTranslating;
    const { annotationMap, undoStack, redoStack } = globals;
    const newer = (index: number): boolean => globals.dirty.has(index) || (lastEdit[index] ?? 0) > asked
        || (inHand && index === globals.currentFrameIndex);
    globals.annotationMap = globals.frames.map(({ frame_number }, index) => {
        if (newer(index)) return annotationMap[index] ?? [];
        const save = waiting.get(frame_number);
        if (save) return save.map(({ object }) => object);
        const data = byFrame[frame_number];
        return data ? [...data.annotations, ...data.preannotations] : [];
    });
    globals.annotations = globals.annotationMap[globals.currentFrameIndex] ?? [];
    globals.annotationMap[globals.currentFrameIndex] = globals.annotations;
    globals.undoStack = globals.frames.map((_, index) => (newer(index) ? undoStack[index] ?? [] : []));
    globals.redoStack = globals.frames.map((_, index) => (newer(index) ? redoStack[index] ?? [] : []));
    if (globals.selectedAnnotation && !globals.annotations.includes(globals.selectedAnnotation)) selectAnnotation(null);
    showSaveState();
    drawImage();
    drawTimeline();
    renderVideoPanel();
    updateVideoKeypointsHint();
}

/** Take the open video's frames away: until the next one's are here there is nothing to edit, or to save under its name. */
function clearFrames(): void {
    globals.isDrawing = globals.isDragging = globals.isTranslating = false;
    globals.currentAnnotation = null;
    resetVideoKeypoints();
    selectAnnotation(null);
    globals.frames = [];
    globals.annotationMap = [];
    globals.annotations = [];
    globals.undoStack = [];
    globals.redoStack = [];
    globals.dirty.clear();
    lastEdit = [];
    globals.currentFrameIndex = 0;
}

/** Counts the videos asked for: one that loads after a later one is not shown. */
let videosAsked = 0;

async function loadVideo(item: HTMLElement): Promise<void> {
    const turn = ++videosAsked;
    const superseded = (): boolean => turn !== videosAsked;
    await flushVideoTimeline();
    if (superseded()) return;
    // Unsent frames are kept and retried, so the next video loads whatever the save does.
    void saveFrames();
    clearFrames();
    pause();
    videoItems.forEach(other => other.classList.toggle('selected', other === item));
    globals.currentItem = item;
    globals.currentVideoId = Number(item.dataset.videoId);
    showSavesOf(videoKey(globals.currentVideoId));
    globals.fps = Number(item.dataset.fps) || 30;
    requireId('video-name').textContent = item.dataset.filename ?? '';
    const overlay = requireId('loading-overlay');
    overlay.hidden = false;
    try {
        const loaded = new Promise<void>((resolve, reject) => {
            video.addEventListener('loadeddata', () => resolve(), { once: true });
            video.addEventListener('error', () => reject(new Error(video.error?.message || 'the browser cannot play it')), { once: true });
        });
        // A freshly loaded video presents its first frame: its time is the offset.
        const firstFrame = new Promise<number>(resolve => {
            measureStart = resolve;
            setTimeout(() => resolve(0), 2000);
        });
        // A seek still waiting belongs to the previous video.
        pendingSeek = null;
        video.src = item.dataset.url ?? '';
        video.load();
        await loaded;
        if (superseded()) return;
        startTime = await firstFrame;
        if (superseded()) return;
        measureStart = null;
        const frames = await api.videos.frames(projectName, globals.currentVideoId);
        if (superseded()) return;
        globals.frames = frames.sort((a, b) => a.frame_number - b.frame_number);
        indexOfFrame = new Map(globals.frames.map((f, i) => [f.frame_number, i]));
        requireId('frame-total').textContent = String(frameNumber(globals.frames.length - 1));
        frameInput.max = String(frameNumber(globals.frames.length - 1));
        globals.selectedRange = null;
        globals.timelineZoom = 1;
        globals.timelineOffset = 0;
        await reloadAnnotations();
        if (superseded()) return;
        await loadVideoTimeline(globals.currentVideoId, config.canWrite !== false);
        if (superseded()) return;
        // The event and segment tasks come with it.
        refreshShortcutsHelp();
        resizeCanvas();
        resetView();
        resizeTimelineCanvas();
        describeRange();
        seek(0);
        updateClock();
        updatePlayhead();
    } catch (e) {
        if (!superseded()) notifyError('Could not load the video', e, { retry: () => void loadVideo(item) });
    } finally {
        if (!superseded()) overlay.hidden = true;
    }
}

function navigateVideo(direction: number): void {
    if (!videoItems.length || !globals.currentItem) return;
    const next = (videoItems.indexOf(globals.currentItem) + direction + videoItems.length) % videoItems.length;
    void loadVideo(videoItems[next]);
}

videoItems.forEach(item => item.addEventListener('click', () => void loadVideo(item)));

// ------------------------------------------------------------------- saving

/**
 * Save the frames edited since the last save, through the save chip; true
 * once the server has them. Sent as drafts, so the tracked boxes on those
 * frames stay proposals; accepting them is its own action. A failed save
 * keeps them, and its retry sends the last save made of each. One frame the
 * server refuses does not hold the others back.
 */
function saveFrames(): Promise<boolean> {
    const videoId = globals.currentVideoId;
    if (videoId === null) return Promise.resolve(true);
    const frames = unsent.get(videoId) ?? new Map<number, FrameSave>();
    // A box being drawn is not on its frame yet.
    const drawing = globals.isDrawing ? globals.currentAnnotation : null;
    for (const index of globals.dirty) {
        frames.set(frameNumber(index), (globals.annotationMap[index] ?? []).filter((object) => object !== drawing)
            .map((object) => ({ object, copy: deepCopy(object) })));
    }
    globals.dirty.clear();
    if (!frames.size) return Promise.resolve(true);
    unsent.set(videoId, frames);
    return trackSave(videoKey(videoId), `Draft, ${plural(frames.size, 'frame')}`, true, async () => {
        let refused: unknown = null;
        for (const [frame, save] of [...frames]) {
            for (const { object, copy } of save) {
                if (copy.isPreannotation || copy.track_id != null) continue;
                const track = await ensureTrack(projectName, videoId, object, false);
                if (track === null) throw new Error('The track could not be created');
                copy.track_id = track;
            }
            try {
                await api.videos.saveFrameAnnotations(projectName, videoId, frame, save.map(({ copy }) => copy), true);
            } catch (error) {
                if (retryable(error)) throw error;
                refused ??= error;
                continue;
            }
            // Saved again meanwhile: the later save is still to be sent.
            if (frames.get(frame) === save) frames.delete(frame);
        }
        if (!frames.size) unsent.delete(videoId);
        showSaveState(videoId);
        if (refused) throw refused;
    });
}

/** Save the video's frames and its item response (fields, events, segments). */
async function saveVideoAll(): Promise<void> {
    if (!(await validateVideoResponse())) return;
    if (!(await saveVideoResponse())) return;
    await saveFrames();
}

requireId('save-btn').addEventListener('click', () => void saveVideoAll());
requireId('accept-btn').addEventListener('click', async () => {
    const videoId = globals.currentVideoId;
    if (videoId === null || !(await saveFrames())) return;
    try {
        const { accepted } = await api.predictions.accept(projectName, {
            min_confidence: 0, video_id: videoId,
        });
        await reloadAnnotations();
        const noun = keypointsTask ? `pose${accepted === 1 ? '' : 's'}` : `box${accepted === 1 ? '' : 'es'}`;
        notify({ tone: 'ok', title: `Accepted ${accepted.toLocaleString()} tracked ${noun}` });
    } catch (e) {
        notifyError('Could not accept the tracked boxes', e);
    }
});
initEditorSaves(requireId('save-chip-host'), (key) =>
    videoItems.find((item) => videoKey(Number(item.dataset.videoId)) === key)?.dataset.filename ?? 'this video');

// ----------------------------------------------------------------- tracking

let method: TrackMethod | null = null;
const methodButtons = queryAll<HTMLButtonElement>('.method-option');

/** The range to track: the selection, or the whole video. */
function trackingRange(): { start: number; end: number } {
    return globals.selectedRange ?? { start: 0, end: globals.frames.length - 1 };
}

/** The keyframes in the range: what people drew, never earlier tracker output. */
function trackingSeeds(): TrackSeed[] {
    const { start, end } = trackingRange();
    const seeds: TrackSeed[] = [];
    for (let i = start; i <= end; i++) {
        for (const a of globals.annotationMap[i] ?? []) {
            if (a.isPreannotation) continue;
            if (keypointsTask || a.type === 'keypoints') {
                if (a.type !== 'keypoints' || !a.keypoints) continue;
                seeds.push({
                    label: a.label,
                    keypoints: a.keypoints.map(([x, y, v]) => [x, y, v] as Keypoint),
                    ...(a.attributes ? { attributes: a.attributes } : {}),
                    ...(a.track_id != null ? { track_id: a.track_id } : {}),
                    keyframe_frame: frameNumber(i),
                });
                continue;
            }
            let box: [number, number, number, number] = [a.x ?? 0, a.y ?? 0, a.width ?? 0, a.height ?? 0];
            if (a.type === 'polygon' && a.points?.length) {
                const xs = a.points.map(p => p.x);
                const ys = a.points.map(p => p.y);
                box = [Math.min(...xs), Math.min(...ys), Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)];
            }
            seeds.push({
                label: a.label, bbox: box, keyframe_frame: frameNumber(i),
                ...(a.attributes ? { attributes: a.attributes } : {}),
                ...(a.track_id != null ? { track_id: a.track_id } : {}),
            });
        }
    }
    return seeds;
}

function asMethod(value: string | undefined): TrackMethod | null {
    return value === 'cv2' || value === 'interpolate' || value === 'sam2'
        || value === 'flow' || value === 'pose' ? value : null;
}

function selectMethod(next: TrackMethod | null): void {
    method = next;
    methodButtons.forEach(button => {
        const on = button.dataset.method === next;
        button.classList.toggle('selected', on);
        button.setAttribute('aria-checked', String(on));
    });
    queryAll('.vv-options', trackerModal).forEach(panel => { panel.hidden = panel.dataset.for !== next; });
    startTracking.disabled = next === null;
}

function fillSelect(select: HTMLSelectElement, values: string[], label: (value: string) => string,
                    note: (value: string) => string = () => ''): void {
    select.replaceChildren(...values.map((value) => {
        const option = new Option(label(value), value);
        if (note(value)) option.dataset.desc = note(value);
        return option;
    }));
}

async function openTracker(): Promise<void> {
    if (!globals.frames.length) return;
    pause();
    // Tracking reads the keyframes from the server.
    if (!(await saveFrames())) return;
    trackingOptions ??= await api.videos.trackingOptions();
    const { start, end } = trackingRange();
    const keyframes = new Set(trackingSeeds().map(s => s.keyframe_frame)).size;
    requireId('tracker-range').textContent =
        `Frames ${frameNumber(start)}–${frameNumber(end)} · ${keyframes} keyframe${keyframes === 1 ? '' : 's'}`
        + (globals.selectedRange ? '' : ' (no range selected: the whole video)')
        + (keyframes ? '' : '. Draw a box on a frame in the range first: that frame becomes a keyframe.');
    for (const button of methodButtons) {
        const value = asMethod(button.dataset.method);
        if (value === null) continue;
        const needs = value === 'interpolate' ? 2 : 1;
        const keypointMethod = value === 'flow' || value === 'pose';
        // Only SAM draws outlines, so a segmentation project tracks with it alone;
        // keypoints use interpolation, optical flow or a pose model.
        button.hidden = keypointsTask
            ? !(keypointMethod || value === 'interpolate')
            : keypointMethod || (outlines && value !== 'sam2');
        button.disabled = !trackingOptions.methods.includes(value) || keyframes < needs;
        // Why it cannot be picked, on the card itself: a disabled button shows no tooltip.
        button.querySelector('.method-option__reason')?.remove();
        const reason = !trackingOptions.methods.includes(value)
            ? 'Not installed on this server'
            : keyframes < needs ? `Needs ${plural(needs, 'keyframe')} in the range` : '';
        if (reason) button.append(Object.assign(document.createElement('em'), { className: 'method-option__reason', textContent: reason }));
    }
    fillSelect(requireId<HTMLSelectElement>('tracker-type'), trackingOptions.opencv_trackers,
        v => v.toUpperCase(), v => TRACKER_NOTES[v] ?? '');
    fillSelect(requireId<HTMLSelectElement>('sam-model'), trackingOptions.sam_models,
        v => v.replace('facebook/sam2.1-hiera-', 'SAM 2.1 ').replace('base-plus', 'base+'));
    const firstUsable = methodButtons.find(b => !b.disabled && !b.hidden);
    selectMethod(asMethod(firstUsable?.dataset.method));
    openModal(trackerModal, true);
}

const METHOD_NAMES: Record<TrackMethod, string> = {
    interpolate: 'Interpolating', cv2: 'Tracking', sam2: 'Tracking with SAM 2.1',
    flow: 'Tracking points with optical flow', pose: 'Tracking points with the pose model',
};

/** How the tray shows a tracking job; `retry` runs the same request again. */
function trackingView(videoId: number, name: string, title: string, retry?: () => void): JobView {
    return {
        noun: 'Tracking',
        icon: 'fa-route',
        title: () => title,
        meta: [name],
        done: async (job) => {
            // The video in view shows the new proposals before the card says they are there.
            if (globals.currentVideoId === videoId && await saveFrames()) await reloadAnnotations();
            const tracked = job.result?.frames;
            const frames = typeof tracked === 'number' ? tracked : 0;
            const what = keypointsTask ? 'poses' : 'boxes';
            return { title: `Tracked ${plural(frames, 'frame')}`, body: `${name}: dashed ${what} are proposals until accepted.` };
        },
        retry,
    };
}

const videoName = (videoId: number): string =>
    videoItems.find((item) => Number(item.dataset.videoId) === videoId)?.dataset.filename ?? 'a video';

async function runTracking(): Promise<void> {
    if (!method || globals.currentVideoId === null) return;
    const { start, end } = trackingRange();
    const body = {
        method,
        kind: keypointsTask ? 'keypoints' as const : 'shape' as const,
        start_frame: frameNumber(start),
        end_frame: frameNumber(end),
        annotations: trackingSeeds(),
        tracker_type: requireId<HTMLSelectElement>('tracker-type').value || undefined,
        use_keyframes: requireId<HTMLInputElement>('use-keyframes').checked,
        output_type: outlines ? 'mask' as const : 'bbox' as const,
        sam_model: requireId<HTMLSelectElement>('sam-model').value || undefined,
        device: requireId<HTMLSelectElement>('sam-device').value,
    };
    const videoId = globals.currentVideoId;
    const run = async (): Promise<void> => {
        try {
            const job = await api.videos.track(projectName, videoId, body);
            const title = `${METHOD_NAMES[body.method]} frames ${body.start_frame}–${body.end_frame}`;
            void followJob(job, trackingView(videoId, videoName(videoId), title, () => void run()));
        } catch (e) {
            notifyError('Could not start tracking', e, { retry: () => void run() });
        }
    };
    // The tray follows the run: the video stays in reach meanwhile.
    openModal(trackerModal, false);
    await run();
}

methodButtons.forEach(button => button.addEventListener('click', () => selectMethod(asMethod(button.dataset.method))));
startTracking.addEventListener('click', () => void runTracking());
closeTracking.addEventListener('click', () => openModal(trackerModal, false));
// A run started before this page was opened (or reloaded) is still a job on the server.
void reattachJobs((job) => {
    const match = job.kind === 'track' ? job.target?.match(/^track:(.+):(\d+)$/) : null;
    if (!match || match[1] !== projectName) return null;
    const videoId = Number(match[2]);
    return trackingView(videoId, videoName(videoId), 'Tracking');
}).catch((): void => undefined);
requireId('vf-tracker-btn').addEventListener('click', () => void openTracker());

// ------------------------------------------------------------------- export

const exportModal = requireId('export-modal');
const exportStart = requireId<HTMLButtonElement>('export-start');
let exportFormat: string | null = null;

queryAll<HTMLButtonElement>('.format-option', exportModal).forEach(option => option.addEventListener('click', () => {
    queryAll('.format-option', exportModal).forEach(other => other.classList.toggle('selected', other === option));
    exportFormat = option.dataset.value ?? null;
    exportStart.disabled = false;
}));

requireId('export-btn').addEventListener('click', () => {
    const list = requireId('videos-checkboxes');
    list.replaceChildren(...videoItems.map(item => {
        const name = item.dataset.filename ?? '';
        return h('label', { class: 'vv-check' }, h('input', { type: 'checkbox', class: 'vf-check', value: name, checked: true }), name);
    }));
    openModal(exportModal, true);
});
requireId('export-cancel').addEventListener('click', () => openModal(exportModal, false));
exportStart.addEventListener('click', async () => {
    const videos = queryAll<HTMLInputElement>('#videos-checkboxes input:checked').map(input => input.value);
    const format = exportFormat;
    if (!format || !videos.length) {
        notify({ tone: 'warn', title: 'Pick a format and at least one video' });
        return;
    }
    // The export reads the annotations from the server.
    if (!(await saveFrames())) return;
    const extractFrames = requireId<HTMLInputElement>('extract-frames').checked;
    const formatName = exportModal.querySelector('.format-option.selected span')?.textContent ?? format;
    openModal(exportModal, false);
    void downloadInTray({
        title: `Exporting ${formatName} · ${plural(videos.length, 'video')}`,
        done: `Exported ${formatName} · ${plural(videos.length, 'video')}`,
        noun: 'Export',
        fallbackName: `${projectName}_${format}.zip`,
        request: (signal) => api.projects.exportDataset(projectName, { format, videos, extract_frames: extractFrames }, signal),
    });
});

// ----------------------------------------------------------------- toolbar

byId('rect-mode')?.addEventListener('click', () => setMode('rect'));
byId('polygon-mode')?.addEventListener('click', () => setMode('polygon'));
byId('keypoints-mode')?.addEventListener('click', () => setMode('keypoints'));
byId('select-mode')?.addEventListener('click', () => setMode('select'));
requireId('undo-btn').addEventListener('click', undo);
requireId('redo-btn').addEventListener('click', redo);
requireId('delete-btn').addEventListener('click', () => void deleteSelected());
requireId('duplicate-btn').addEventListener('click', duplicateSelected);
requireId('grid-btn').addEventListener('click', () => setGridEnabled(!globals.gridEnabled));
requireId('reset-view').addEventListener('click', resetView);
requireId('zoom-in-btn').addEventListener('click', () => zoomBy(1.2));
requireId('zoom-out-btn').addEventListener('click', () => zoomBy(1 / 1.2));
requireId('prev-video-btn').addEventListener('click', () => navigateVideo(-1));
requireId('next-video-btn').addEventListener('click', () => navigateVideo(1));
setMode(keypointsTask ? 'keypoints' : outlines ? 'polygon' : 'rect');

// --------------------------------------------------------------- keyframes

/** Make the selected tracked (or interpolated) object a human keyframe on this frame. */
function makeKeyframe(): void {
    const selected = globals.selectedAnnotation;
    if (!selected || !globals.annotations.includes(selected)) return;
    if (!selected.isPreannotation) return;
    pushToUndoStack();
    selected.isPreannotation = false;
    delete selected.confidence;
    delete selected.origin;
    edited();
    drawImage();
    renderVideoPanel();
    updateVideoKeypointsHint();
    notify({ tone: 'ok', title: `Frame ${frameNumber(globals.currentFrameIndex)} is a keyframe for ${selected.label}` });
}

/** Run Lucas-Kanade optical flow on the selected pose from this keyframe to the end. */
function trackSelectedKeypoints(): void {
    const selected = globals.selectedAnnotation;
    const videoId = globals.currentVideoId;
    if (!selected || selected.type !== 'keypoints' || videoId === null) return;
    if (selected.isPreannotation) {
        notify({
            tone: 'warn', title: 'Make this frame a keyframe first',
            body: 'Use Make keyframe, then track the points.',
        });
        return;
    }
    void (async () => {
        if (!(await saveFrames())) return;
        const startNumber = frameNumber(globals.currentFrameIndex);
        const lastNumber = frameNumber(globals.frames.length - 1);
        const byFrame = await api.videos.annotations(projectName, videoId);
        const seeds: TrackSeed[] = [];
        for (const [frame, group] of Object.entries(byFrame)) {
            const number = Number(frame);
            if (number < startNumber || number > lastNumber) continue;
            for (const annotation of group.annotations) {
                if (annotation.type !== 'keypoints' || !annotation.keypoints) continue;
                if (selected.track_id != null) {
                    if (annotation.track_id !== selected.track_id) continue;
                } else if (annotation.label !== selected.label || annotation.track_id != null) {
                    continue;
                }
                seeds.push({
                    label: annotation.label,
                    keypoints: annotation.keypoints,
                    ...(annotation.attributes ? { attributes: annotation.attributes } : {}),
                    ...(annotation.track_id != null ? { track_id: annotation.track_id } : {}),
                    keyframe_frame: number,
                });
            }
        }
        if (!seeds.some(seed => seed.keyframe_frame === startNumber)) {
            notify({ tone: 'warn', title: 'No keyframe here', body: 'Make this frame a keyframe first.' });
            return;
        }
        const run = async (): Promise<void> => {
            try {
                const job = await api.videos.track(projectName, videoId, {
                    method: 'flow', kind: 'keypoints',
                    start_frame: startNumber, end_frame: lastNumber, annotations: seeds,
                });
                void followJob(job, trackingView(
                    videoId, videoName(videoId),
                    `Tracking points ${startNumber}\u2013${lastNumber}`,
                    () => void run(),
                ));
            } catch (e) {
                notifyError('Could not track the points', e, { retry: () => void run() });
            }
        };
        await run();
    })().catch((e: unknown) => notifyError('Could not track the points', e));
}

globals.actions = {
    makeKeyframe,
    trackSelectedKeypoints,
    openTracker: () => void openTracker(),
    snapshot: pushToUndoStack,
    edited,
    draw: drawImage,
    refreshTimeline: drawTimeline,
    saveFrames,
    seek: (index: number) => seek(index, false),
};

initVideoKeypoints({ draw: drawImage, edited, snapshot: pushToUndoStack });
initVideoPanel();
initTimelineItems({ project: projectName, writable: config.canWrite !== false, redraw: () => drawTimeline() });

// ---------------------------------------------------------------- keyboard

const onObject = (run: () => void): Handler => ({ run, when: () => globals.selectedAnnotation !== null });
const seekTo = (index: () => number, when: () => boolean): Handler => ({
    repeats: true,
    run: () => {
        pause();
        seek(index());
    },
    when,
});
const hasEarlier = (): boolean => globals.currentFrameIndex > 0;
const hasLater = (): boolean => globals.currentFrameIndex < globals.frames.length - 1;
const anotherVideo = (direction: -1 | 1): Handler => ({ run: () => navigateVideo(direction), when: () => videoItems.length > 1 });
const timelineStep = (direction: -1 | 1): Handler => ({ run: () => jumpTimeline(direction), when: canJumpTimeline });
const keyframe = (step: -1 | 1): Handler => ({
    repeats: true,
    run: () => {
        pause();
        stepKeyframe(step);
    },
});
const tool = (id: string): Handler => ({ run: () => requireId(id).click(), when: () => isPressable(id) });

const handlers: Handlers = {
    'palette.open': () => void openPalette(classes.map((name): Command => ({
        label: name, group: 'Class', colour: globals.classColors[name], key: classKeys.keyFor(name),
        // Found by name it is wanted, where a second click on it lets go of it.
        run: () => {
            if (globals.selectedClass !== name) selectClass(classCells.find(tag => tag.dataset.class === name) ?? null);
        },
    }))),
    'help.open': toggleShortcutsHelp,
    'guide.open': () => void openGuide(),
    'video.save': () => void saveVideoAll(),
    'classes.search': () => requireId('class-search-input').focus(),
    'video.play': () => (video.paused ? play() : pause()),
    'video.frame_previous': seekTo(() => globals.currentFrameIndex - 1, hasEarlier),
    'video.frame_next': seekTo(() => globals.currentFrameIndex + 1, hasLater),
    'video.keyframe_previous': keyframe(-1),
    'video.keyframe_next': keyframe(1),
    'video.first': seekTo(() => 0, hasEarlier),
    'video.last': seekTo(() => globals.frames.length - 1, hasLater),
    'video.loop': () => loopButton.click(),
    'video.previous': anotherVideo(-1),
    'video.next': anotherVideo(1),
    'keypoints.occluded': { run: toggleOccluded, when: isPlacingKeypoints },
    'keypoints.skip': { run: skipKeypoint, when: isPlacingKeypoints },
    'timeline.segment': { run: startSegmentHold, release: finishSegmentHold },
    'timeline.event': markEvent,
    'timeline.previous': timelineStep(-1),
    'timeline.next': timelineStep(1),
    'range.start': () => markRange('start'),
    'range.end': () => markRange('end'),
    'range.clear': { run: clearRange, when: () => globals.selectedRange !== null },
    'video.track': () => void openTracker(),
    'video.keyframe': { run: makeKeyframe, when: () => globals.selectedAnnotation?.isPreannotation === true },
    'timeline.zoom_in': { run: () => zoomTimeline(1.5), repeats: true, when: canZoomTimelineIn },
    'timeline.zoom_out': { run: () => zoomTimeline(1 / 1.5), repeats: true, when: canZoomTimelineOut },
    'edit.undo': { run: undo, repeats: true, when: () => Boolean(globals.undoStack[globals.currentFrameIndex]?.length) },
    'edit.redo': { run: redo, repeats: true, when: () => Boolean(globals.redoStack[globals.currentFrameIndex]?.length) },
    'edit.delete': {
        run: () => void (globals.selectedAnnotation ? deleteSelected() : deleteSelectedTimelineItem()),
        when: () => globals.selectedAnnotation !== null || timelineSelection() !== null,
    },
    'edit.duplicate': onObject(duplicateSelected),
    'edit.copy': onObject(() => { copyBuffer = deepCopy(globals.selectedAnnotation); }),
    'edit.paste': { run: () => { if (copyBuffer) addCopy(copyBuffer); }, when: () => copyBuffer !== null },
    'edit.deselect': onObject(() => {
        selectAnnotation(null);
        drawImage();
    }),
    'attributes.mode': { run: toggleAttributeMode, when: hasObjects },
    'tool.select': tool('select-mode'),
    'tool.rect': tool('rect-mode'),
    'tool.polygon': tool('polygon-mode'),
    'tool.video_keypoints': tool('keypoints-mode'),
    'video.fit': resetView,
    'view.grid': () => setGridEnabled(!globals.gridEnabled),
    'video.zoom_in': { run: () => zoomBy(1.2), repeats: true },
    'video.zoom_out': { run: () => zoomBy(1 / 1.2), repeats: true },
};

/** Esc ends the polygon being drawn. */
const polygonKeys: KeyLayer = (combo) => {
    if (combo !== 'esc' || globals.currentAnnotation?.type !== 'polygon') return false;
    commitPolygon();
    return true;
};

/** Esc lets go of what is selected, then of the range. */
const escKeys: KeyLayer = (combo) => {
    if (combo !== 'esc') return false;
    if (globals.selectedAnnotation) {
        selectAnnotation(null);
        drawImage();
    } else if (timelineSelection()) clearTimelineSelection();
    else if (globals.selectedRange) clearRange();
    else return false;
    return true;
};

const classLayer: KeyLayer = (combo) => {
    const name = classKeys.classFor(combo);
    const tag = classCells.find(cell => cell.dataset.class === name);
    if (!tag) return false;
    selectClass(tag);
    return true;
};

/** A hotkey of the selected object's attributes: Alt with a digit. */
const attributeLayer: KeyLayer = (combo) => {
    const selected = globals.selectedAnnotation;
    const found = selected && attributesOf(selected).find(({ defn }) => hotkeyOf(defn) === combo);
    const next = found && nextValue(found.defn, found.value);
    if (!selected || !found || next === undefined) return false;
    void setAttribute(selected, found.defn.key, next);
    return true;
};

initVideoAttributes({
    select: () => setMode('select'),
    frame: (bounds) => {
        const { minZoom, maxZoom } = globals.viewport;
        const view = { width: canvas.width, height: canvas.height, minZoom, maxZoom };
        Object.assign(globals.viewport, frameObject(bounds, view, fitZoom()));
        clampView();
    },
    fit: resetView,
    draw: drawImage,
});
initGuide({ project: projectName, writable: config.canWrite === true });
initActions({
    editor: 'video',
    // Every task of a video is in hand at once, its events and segments too.
    types: () => [...config.tasks.map(task => task.type), ...timelineTasks().map(task => task.type)],
    active: () => document.querySelector('.modal.is-open') === null,
    readOnly: () => config.canWrite === false,
    // What is being drawn comes first: its Esc ends it, not the mode around it.
    layers: [videoKeypointsKeys, polygonKeys, attributeModeKeys, escKeys, classLayer, attributeLayer,
             (combo) => fieldKeys(timelineStore(), combo)],
    handlers,
});
initShortcutsHelp();
void offerGuide();

// ------------------------------------------------------------------- start

describeRange();
for (const item of videoItems) {
    const img = item.querySelector<HTMLImageElement>('img');
    if (img) thumbnail(img).catch(() => img.removeAttribute('src'));
}
if (videoItems.length) void loadVideo(videoItems[0]);
