import { byId, errorText, isTypingTarget, queryAll, readConfig, requireId } from './dom.js';
import type { Annotation, AppConfig, Point, TrackingOptions, TrackMethod, TrackSeed } from './types.js';
import { api, waitForJob, downloadResponse } from './api.js';
import { globals } from './video_globals.js';
import type { EditorMode } from './video_globals.js';
import { inkOn } from './color.js';
import { classColour, drawLabelTag, getResolvedAnnotationStyle, setCurrentStyleConfig } from './annotationStyles.js';
import { deleteConfirmed, mountDisplayPopover, onPreferencesChange, preferences } from './preferences.js';
import { renderShortcuts } from './shortcutsHelp.js';
import { toCanvasCoords, deepCopy } from './video_utils.js';
import {
    drawTimeline,
    resizeTimelineCanvas,
    setupTimelineEventListeners,
    updatePlayhead,
    zoomTimeline,
} from './timeline_helpers.js';
import { setupAnnotationInteractions } from './videoAnnotationInteraction.js';
import { bindLabelSearch } from './labelSearch.js';

type ToastType = 'info' | 'success' | 'warning' | 'error';

const config = readConfig<AppConfig>();
const { setupType, projectName, classes } = config;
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
const saveState = requireId('save-state');
const trackerModal = requireId('tracker-modal');
const startTracking = requireId<HTMLButtonElement>('start-tracking');
const closeTracking = requireId<HTMLButtonElement>('cancel-tracking');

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

const SHORTCUTS: Array<[string[], string]> = [
    [['Space'], 'Play / pause'],
    [['←', '→'], 'Previous / next frame'],
    [['Shift', '← →'], 'Previous / next keyframe'],
    [['Home', 'End'], 'First / last frame'],
    [['I', 'O'], 'Range starts / ends here'],
    [['Shift', 'Drag'], 'Select a range on the timeline'],
    [['Ctrl', 'Wheel'], 'Zoom the timeline'],
    [['T'], 'Track through the range'],
    [['L'], 'Loop'],
    [['R', 'P', 'S'], 'Rectangle / polygon / select'],
    [['1–9'], 'Pick a label'],
    [['Ctrl', 'S'], 'Save'],
    [['Ctrl', 'Z'], 'Undo'],
    [['Delete'], 'Delete selected'],
    [['Ctrl', 'C / V'], 'Copy / paste a shape'],
    [['F'], 'Fit the frame'],
    [['G'], 'Toggle the grid'],
    [['Esc'], 'Close the polygon, or clear the range'],
];

// ------------------------------------------------------------------ toasts

function showToast(message: string, type: ToastType = 'info'): void {
    const container = byId('toast-container');
    if (!container) return;
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.setAttribute('role', type === 'error' ? 'alert' : 'status');
    toast.textContent = message;
    container.append(toast);
    setTimeout(() => {
        toast.classList.add('is-leaving');
        setTimeout(() => toast.remove(), 250);
    }, type === 'error' ? 7000 : 3500);
}

function openModal(modal: HTMLElement, open: boolean): void {
    modal.classList.toggle('is-open', open);
}

function confirmAction(message: string): Promise<boolean> {
    const modal = requireId('confirm-modal');
    requireId('confirm-message').textContent = message;
    openModal(modal, true);
    return new Promise(resolve => {
        const done = (answer: boolean) => {
            openModal(modal, false);
            resolve(answer);
        };
        requireId('confirm-yes').onclick = () => done(true);
        requireId('confirm-cancel').onclick = () => done(false);
    });
}

// ------------------------------------------------------------------ labels

setCurrentStyleConfig(config.annotationStyleConfig, classes);
globals.classColors = Object.fromEntries(classes.map(cls => [cls, classColour(cls)]));
mountDisplayPopover();
renderShortcuts(SHORTCUTS);

function selectClass(tag: HTMLElement | null): void {
    const selecting = tag !== null && !tag.classList.contains('selected');
    classCells.forEach(other => other.classList.toggle('selected', selecting && other === tag));
    globals.selectedClass = selecting && tag ? tag.dataset.class ?? null : null;
}

classCells.forEach(tag => {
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

function showSaveState(): void {
    const count = globals.dirty.size;
    saveState.textContent = count ? `${count} unsaved frame${count === 1 ? '' : 's'}` : '';
}

/** The shown frame changed: keep it, mark it for saving, redraw the timeline. */
function edited(): void {
    globals.annotationMap[globals.currentFrameIndex] = globals.annotations;
    globals.dirty.add(globals.currentFrameIndex);
    showSaveState();
    drawTimeline();
}

function pushToUndoStack(): void {
    (globals.undoStack[globals.currentFrameIndex] ??= []).push(deepCopy(globals.annotations));
}

function undo(): void {
    const previous = globals.undoStack[globals.currentFrameIndex]?.pop();
    if (!previous) return;
    globals.annotations = previous;
    globals.selectedAnnotation = null;
    edited();
    drawImage();
}

function deleteSelected(): void {
    const selected = globals.selectedAnnotation;
    if (!selected || !globals.annotations.includes(selected) || !deleteConfirmed(selected.label)) return;
    pushToUndoStack();
    globals.annotations.splice(globals.annotations.indexOf(selected), 1);
    globals.selectedAnnotation = null;
    edited();
    drawImage();
}

function addCopy(annotation: Annotation): void {
    pushToUndoStack();
    const copy = deepCopy(annotation);
    copy.isPreannotation = false;
    delete copy.confidence;
    delete copy.origin;
    globals.annotations.push(copy);
    globals.selectedAnnotation = copy;
    edited();
    drawImage();
}

function setMode(mode: EditorMode): void {
    if (globals.currentAnnotation?.type === 'polygon' && !globals.currentAnnotation.closed) {
        globals.currentAnnotation = null;
        globals.previewPoint = null;
    }
    globals.mode = mode;
    byId('rect-mode')?.classList.toggle('active', mode === 'rect');
    byId('polygon-mode')?.classList.toggle('active', mode === 'polygon');
    byId('select-mode')?.classList.toggle('active', mode === 'select');
    drawImage();
}

function setGridEnabled(enabled: boolean): void {
    globals.gridEnabled = enabled;
    byId('grid-btn')?.classList.toggle('active', enabled);
    drawImage();
}

function closeCurrentPolygon(): void {
    const draft = globals.currentAnnotation;
    if (draft?.type !== 'polygon' || (draft.points?.length ?? 0) < 3) return;
    draft.closed = true;
    globals.annotations.push(draft);
    globals.currentAnnotation = null;
    globals.previewPoint = null;
    edited();
    drawImage();
}

// ------------------------------------------------------------------- canvas

function resizeCanvas(): void {
    canvas.width = stage.clientWidth;
    canvas.height = stage.clientHeight;
    drawImage();
}

function resetView(): void {
    if (!video.videoWidth) return;
    // Clear of the tool rail on the right.
    const margin = 24;
    const rail = 64;
    globals.viewport.zoom = Math.min(
        (canvas.width - margin * 2 - rail * 2) / video.videoWidth, (canvas.height - margin * 2) / video.videoHeight);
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

    // The project's layout with the person's display preferences on top;
    // tracked and interpolated boxes are proposals, so they draw dashed.
    const selected = globals.selectedAnnotation;
    for (const a of globals.annotations) {
        const style = getResolvedAnnotationStyle(a, {
            selected: a === selected,
            dimmed: preferences.dim_unselected && selected !== null && a !== selected,
        });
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
    }
    if (selected) drawHandles(ctx, selected);
}

setupAnnotationInteractions({ draw: drawImage, snapshot: pushToUndoStack, clampView, edited });
onPreferencesChange(drawImage);
new ResizeObserver(() => {
    resizeCanvas();
    resetView();
    resizeTimelineCanvas();
}).observe(stage);

// Shift-drag pans; the interaction module leaves Shift alone for this.
canvas.addEventListener('mousedown', e => {
    pause();
    if (!e.shiftKey) return;
    globals.isPanning = true;
    globals.panStart = { x: e.clientX, y: e.clientY };
});
window.addEventListener('mousemove', e => {
    if (!globals.isPanning || !globals.panStart) return;
    globals.viewport.x += e.clientX - globals.panStart.x;
    globals.viewport.y += e.clientY - globals.panStart.y;
    globals.panStart = { x: e.clientX, y: e.clientY };
    drawImage();
});
window.addEventListener('mouseup', () => { globals.isPanning = false; });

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
    if (document.activeElement !== frameInput) frameInput.value = String(frameNumber(globals.currentFrameIndex));
    const seconds = frameNumber(globals.currentFrameIndex) / globals.fps;
    requireId('current-time').textContent = `${clockText(seconds)} / ${clockText(video.duration || 0)}`;
}

/** Make the frame at `index` the one being edited and shown in the controls. */
function showFrame(index: number): void {
    if (index === globals.currentFrameIndex && globals.annotations === globals.annotationMap[index]) return;
    globals.currentFrameIndex = index;
    globals.annotations = globals.annotationMap[index] ?? [];
    globals.annotationMap[index] = globals.annotations;
    globals.selectedAnnotation = null;
    globals.currentAnnotation = null;
    updateClock();
    updatePlayhead();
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
    showToast(direction > 0 ? 'No keyframe after this frame.' : 'No keyframe before this frame.');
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
});
requireId('mark-in').addEventListener('click', () => markRange('start'));
requireId('mark-out').addEventListener('click', () => markRange('end'));
requireId('clear-range').addEventListener('click', () => { globals.selectedRange = null; describeRange(); });
requireId('tl-zoom-in').addEventListener('click', () => zoomTimeline(1.5));
requireId('tl-zoom-out').addEventListener('click', () => zoomTimeline(1 / 1.5));

async function removeInRange(predictions: boolean): Promise<void> {
    const range = globals.selectedRange;
    if (!range || globals.currentVideoId === null) {
        showToast('Select a range on the timeline first: Shift-drag across it.', 'warning');
        return;
    }
    const what = predictions ? 'tracked boxes and predictions' : 'annotations';
    const span = `frames ${frameNumber(range.start)}–${frameNumber(range.end)}`;
    if (!await confirmAction(`Delete every ${what} on ${span}?`)) return;
    try {
        await saveDirty();
        await api.annotations.deleteRange(projectName, {
            video_id: globals.currentVideoId,
            start_frame: frameNumber(range.start),
            end_frame: frameNumber(range.end),
            predictions,
        });
        await reloadAnnotations();
        showToast(`Deleted the ${what} on ${span}.`, 'success');
    } catch (e) {
        showToast(`Could not delete: ${errorText(e)}`, 'error');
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

async function fetchAnnotations(videoId: number): Promise<void> {
    const byFrame = await api.videos.annotations(projectName, videoId);
    globals.annotationMap = globals.frames.map(({ frame_number }) => {
        const data = byFrame[frame_number];
        return data ? [...data.annotations, ...data.preannotations] : [];
    });
    globals.annotations = globals.annotationMap[globals.currentFrameIndex] ?? [];
    globals.annotationMap[globals.currentFrameIndex] = globals.annotations;
}

async function reloadAnnotations(): Promise<void> {
    if (globals.currentVideoId === null) return;
    await fetchAnnotations(globals.currentVideoId);
    globals.undoStack = globals.frames.map((): Annotation[][] => []);
    globals.dirty.clear();
    globals.selectedAnnotation = null;
    showSaveState();
    drawImage();
    drawTimeline();
}

async function loadVideo(item: HTMLElement): Promise<void> {
    await saveDirty();
    pause();
    videoItems.forEach(other => other.classList.toggle('selected', other === item));
    globals.currentItem = item;
    globals.currentVideoId = Number(item.dataset.videoId);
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
        startTime = await firstFrame;
        measureStart = null;
        const frames = await api.videos.frames(projectName, globals.currentVideoId);
        globals.frames = frames.sort((a, b) => a.frame_number - b.frame_number);
        indexOfFrame = new Map(globals.frames.map((f, i) => [f.frame_number, i]));
        requireId('frame-total').textContent = String(frameNumber(globals.frames.length - 1));
        globals.currentFrameIndex = 0;
        globals.selectedRange = null;
        globals.timelineZoom = 1;
        globals.timelineOffset = 0;
        await reloadAnnotations();
        resizeCanvas();
        resetView();
        resizeTimelineCanvas();
        describeRange();
        seek(0);
        updateClock();
        updatePlayhead();
    } catch (e) {
        showToast(`Could not load the video: ${errorText(e)}`, 'error');
    } finally {
        overlay.hidden = true;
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
 * Save the frames edited since the last save. Sent as drafts, so the tracked
 * boxes on those frames stay proposals; accepting them is its own action.
 */
async function saveDirty(): Promise<void> {
    if (!globals.dirty.size || globals.currentVideoId === null) return;
    const videoId = globals.currentVideoId;
    const failed: number[] = [];
    for (const index of [...globals.dirty]) {
        try {
            await api.videos.saveFrameAnnotations(
                projectName, videoId, frameNumber(index), globals.annotationMap[index] ?? [], true);
            globals.dirty.delete(index);
        } catch {
            failed.push(frameNumber(index));
        }
    }
    showSaveState();
    if (failed.length) throw new Error(`frames ${failed.join(', ')} were not saved`);
}

async function save(): Promise<void> {
    const count = globals.dirty.size;
    try {
        await saveDirty();
        showToast(count ? `Saved ${count} frame${count === 1 ? '' : 's'}.` : 'Nothing to save.', count ? 'success' : 'info');
    } catch (e) {
        showToast(`Save failed: ${errorText(e)}`, 'error');
    }
}

requireId('save-btn').addEventListener('click', () => void save());
requireId('accept-btn').addEventListener('click', async () => {
    if (globals.currentVideoId === null) return;
    try {
        await saveDirty();
        const { accepted } = await api.predictions.accept(projectName, {
            min_confidence: 0, video_id: globals.currentVideoId,
        });
        await reloadAnnotations();
        showToast(`Accepted ${accepted} tracked box${accepted === 1 ? '' : 'es'}.`, 'success');
    } catch (e) {
        showToast(`Could not accept: ${errorText(e)}`, 'error');
    }
});
window.addEventListener('beforeunload', e => { if (globals.dirty.size) e.preventDefault(); });

// ----------------------------------------------------------------- tracking

let method: TrackMethod | null = null;
let runningJob: string | null = null;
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
            let box: [number, number, number, number] = [a.x ?? 0, a.y ?? 0, a.width ?? 0, a.height ?? 0];
            if (a.type === 'polygon' && a.points?.length) {
                const xs = a.points.map(p => p.x);
                const ys = a.points.map(p => p.y);
                box = [Math.min(...xs), Math.min(...ys), Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)];
            }
            seeds.push({ label: a.label, bbox: box, keyframe_frame: frameNumber(i) });
        }
    }
    return seeds;
}

function asMethod(value: string | undefined): TrackMethod | null {
    return value === 'cv2' || value === 'interpolate' || value === 'sam2' ? value : null;
}

function selectMethod(next: TrackMethod | null): void {
    method = next;
    methodButtons.forEach(button => {
        const on = button.dataset.method === next;
        button.classList.toggle('selected', on);
        button.setAttribute('aria-checked', String(on));
    });
    queryAll('.vv-options', trackerModal).forEach(panel => { panel.hidden = panel.dataset.for !== next; });
    startTracking.disabled = next === null || runningJob !== null;
}

function fillSelect(select: HTMLSelectElement, values: string[], label: (value: string) => string): void {
    select.replaceChildren(...values.map(value => new Option(label(value), value)));
}

async function openTracker(): Promise<void> {
    if (!globals.frames.length) return;
    pause();
    await saveDirty().catch((e: unknown) => showToast(`Save failed: ${errorText(e)}`, 'error'));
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
        // Only SAM draws outlines, so a segmentation project tracks with it alone.
        button.hidden = setupType === 'Video Segmentation' && value !== 'sam2';
        button.disabled = !trackingOptions.methods.includes(value) || keyframes < needs;
        button.title = !trackingOptions.methods.includes(value)
            ? 'Not installed on this server'
            : keyframes < needs ? `Needs ${needs} keyframe${needs === 1 ? '' : 's'} in the range` : '';
    }
    fillSelect(requireId<HTMLSelectElement>('tracker-type'), trackingOptions.opencv_trackers,
        v => `${v.toUpperCase()}${TRACKER_NOTES[v] ? ` \u2014 ${TRACKER_NOTES[v]}` : ''}`);
    fillSelect(requireId<HTMLSelectElement>('sam-model'), trackingOptions.sam_models,
        v => v.replace('facebook/sam2.1-hiera-', 'SAM 2.1 ').replace('base-plus', 'base+'));
    const firstUsable = methodButtons.find(b => !b.disabled && !b.hidden);
    selectMethod(asMethod(firstUsable?.dataset.method));
    requireId('tracker-progress').hidden = true;
    openModal(trackerModal, true);
}

function showProgress(percent: number, text: string): void {
    requireId('tracker-progress').hidden = false;
    requireId('tracker-bar').style.width = `${percent}%`;
    requireId('tracker-status').textContent = text;
}

async function runTracking(): Promise<void> {
    if (!method || globals.currentVideoId === null) return;
    const { start, end } = trackingRange();
    const body = {
        method,
        start_frame: frameNumber(start),
        end_frame: frameNumber(end),
        annotations: trackingSeeds(),
        tracker_type: requireId<HTMLSelectElement>('tracker-type').value || undefined,
        use_keyframes: requireId<HTMLInputElement>('use-keyframes').checked,
        output_type: setupType === 'Video Segmentation' ? 'mask' as const : 'bbox' as const,
        sam_model: requireId<HTMLSelectElement>('sam-model').value || undefined,
        device: requireId<HTMLSelectElement>('sam-device').value,
    };
    startTracking.disabled = true;
    closeTracking.textContent = 'Cancel';
    showProgress(0, 'Starting…');
    try {
        const job = await api.videos.track(projectName, globals.currentVideoId, body);
        runningJob = job.id;
        const final = await waitForJob(job.id, status => {
            showProgress(status.progress, status.detail ?? `${Math.round(status.progress)}%`);
        }, 400);
        if (final.state === 'completed') {
            await reloadAnnotations();
            const tracked = final.result?.frames;
            const frames = typeof tracked === 'number' ? tracked : 0;
            showToast(`Tracked ${frames} frame${frames === 1 ? '' : 's'}: dashed boxes are proposals until accepted.`, 'success');
            openModal(trackerModal, false);
        } else if (final.state === 'cancelled') {
            showToast('Tracking cancelled; nothing was stored.', 'info');
            requireId('tracker-progress').hidden = true;
        } else {
            showProgress(0, `Failed: ${final.detail ?? 'no detail'}`);
        }
    } catch (e) {
        showProgress(0, `Failed: ${errorText(e)}`);
    } finally {
        runningJob = null;
        closeTracking.textContent = 'Close';
        startTracking.disabled = method === null;
    }
}

methodButtons.forEach(button => button.addEventListener('click', () => {
    if (runningJob === null) selectMethod(asMethod(button.dataset.method));
}));
startTracking.addEventListener('click', () => void runTracking());
closeTracking.addEventListener('click', () => {
    if (runningJob !== null) void api.jobs.cancel(runningJob);
    else openModal(trackerModal, false);
});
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
        const row = document.createElement('label');
        row.className = 'vv-check';
        const box = document.createElement('input');
        box.type = 'checkbox';
        box.value = item.dataset.filename ?? '';
        box.checked = true;
        row.append(box, ` ${item.dataset.filename ?? ''}`);
        return row;
    }));
    openModal(exportModal, true);
});
requireId('export-cancel').addEventListener('click', () => openModal(exportModal, false));
exportStart.addEventListener('click', async () => {
    const videos = queryAll<HTMLInputElement>('#videos-checkboxes input:checked').map(input => input.value);
    if (!exportFormat || !videos.length) {
        showToast('Pick a format and at least one video.', 'warning');
        return;
    }
    try {
        await saveDirty();
        const response = await api.projects.exportDataset(projectName, {
            format: exportFormat,
            videos,
            extract_frames: requireId<HTMLInputElement>('extract-frames').checked,
        });
        await downloadResponse(response, `${projectName}_${exportFormat}.zip`);
        openModal(exportModal, false);
        showToast('Export ready.', 'success');
    } catch (e) {
        showToast(`Export failed: ${errorText(e)}`, 'error');
    }
});

// ----------------------------------------------------------------- toolbar

byId('rect-mode')?.addEventListener('click', () => setMode('rect'));
byId('polygon-mode')?.addEventListener('click', () => setMode('polygon'));
byId('select-mode')?.addEventListener('click', () => setMode('select'));
requireId('undo-btn').addEventListener('click', undo);
requireId('delete-btn').addEventListener('click', deleteSelected);
requireId('duplicate-btn').addEventListener('click', () => {
    if (globals.selectedAnnotation) addCopy(globals.selectedAnnotation);
});
requireId('grid-btn').addEventListener('click', () => setGridEnabled(!globals.gridEnabled));
requireId('reset-view').addEventListener('click', resetView);
requireId('zoom-in-btn').addEventListener('click', () => zoomBy(1.2));
requireId('zoom-out-btn').addEventListener('click', () => zoomBy(1 / 1.2));
requireId('prev-video-btn').addEventListener('click', () => navigateVideo(-1));
requireId('next-video-btn').addEventListener('click', () => navigateVideo(1));
setMode(setupType === 'Video Segmentation' ? 'polygon' : 'rect');

// ---------------------------------------------------------------- keyboard

document.addEventListener('keydown', e => {
    if (isTypingTarget(e.target) || trackerModal.classList.contains('is-open')) return;
    const key = e.key.toLowerCase();
    const ctrl = e.ctrlKey || e.metaKey;
    const step = (action: () => void) => { e.preventDefault(); action(); };

    if (ctrl) {
        if (key === 's') step(() => void save());
        else if (key === 'z') step(undo);
        else if (key === 'c' && globals.selectedAnnotation) step(() => { copyBuffer = deepCopy(globals.selectedAnnotation); });
        else if (key === 'v' && copyBuffer) step(() => { if (copyBuffer) addCopy(copyBuffer); });
        return;
    }
    switch (e.key) {
        case ' ': step(() => (video.paused ? play() : pause())); return;
        case 'ArrowLeft': step(() => { pause(); if (e.shiftKey) stepKeyframe(-1); else seek(globals.currentFrameIndex - 1); }); return;
        case 'ArrowRight': step(() => { pause(); if (e.shiftKey) stepKeyframe(1); else seek(globals.currentFrameIndex + 1); }); return;
        case 'Home': step(() => { pause(); seek(0); }); return;
        case 'End': step(() => { pause(); seek(globals.frames.length - 1); }); return;
        case 'Delete': case 'Backspace': if (globals.selectedAnnotation) step(deleteSelected); return;
        case 'Escape':
            if (globals.currentAnnotation?.type === 'polygon') step(closeCurrentPolygon);
            else if (globals.selectedAnnotation) step(() => { globals.selectedAnnotation = null; drawImage(); });
            else if (globals.selectedRange) step(() => { globals.selectedRange = null; describeRange(); });
            return;
        case '+': case '=': step(() => zoomTimeline(1.5)); return;
        case '-': step(() => zoomTimeline(1 / 1.5)); return;
    }
    if (/^[1-9]$/.test(e.key)) {
        const tag = classCells[Number(e.key) - 1];
        if (tag) step(() => selectClass(tag.classList.contains('selected') ? null : tag));
        return;
    }
    const actions: Record<string, () => void> = {
        i: () => markRange('start'),
        o: () => markRange('end'),
        t: () => void openTracker(),
        l: () => loopButton.click(),
        f: resetView,
        g: () => setGridEnabled(!globals.gridEnabled),
        r: () => byId('rect-mode')?.click(),
        p: () => byId('polygon-mode')?.click(),
        s: () => setMode('select'),
    };
    if (actions[key] && !e.altKey) step(actions[key]);
});

// ------------------------------------------------------------------- start

describeRange();
for (const item of videoItems) {
    const img = item.querySelector<HTMLImageElement>('img');
    if (img) thumbnail(img).catch(() => img.removeAttribute('src'));
}
if (videoItems.length) void loadVideo(videoItems[0]);
