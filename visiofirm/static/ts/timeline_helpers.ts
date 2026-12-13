import { globals } from './video_globals.js';
import { formatTime } from './video_utils.js';
import type { Annotation } from './types.js';

/**
 * The timeline under the video: a time ruler, one row per label with its
 * keyframes (diamonds, the frames a person annotated) and tracked spans
 * (bars, the frames a tracker or interpolation filled), the selected range
 * and the playhead. Drawn on one canvas in CSS pixels.
 */

const RULER = 22;
const GUTTER = 104;
const ROW = 18;
const MAX_ZOOM_FRAME_PX = 40;

/** What the timeline asks of the editor. */
export interface TimelineHooks {
    /** Show the frame at this index; `scrubbing` while a drag is still moving. */
    seek(index: number, scrubbing: boolean): void;
    /** The selected range changed. */
    rangeChanged(): void;
}

function theme(name: string): string {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function cssWidth(): number {
    return globals.tlCanvas?.clientWidth ?? 0;
}

function frameWidth(): number {
    return ((cssWidth() - GUTTER) * globals.timelineZoom) / Math.max(1, globals.frames.length);
}

/** Canvas x of the left edge of the frame at ``index``. */
function xOf(index: number): number {
    return GUTTER + globals.timelineOffset + index * frameWidth();
}

/** Index of the frame under canvas x, clamped to the video. */
export function indexAt(x: number): number {
    const index = Math.floor((x - GUTTER - globals.timelineOffset) / frameWidth());
    return Math.max(0, Math.min(globals.frames.length - 1, index));
}

function clampOffset(): void {
    const visible = cssWidth() - GUTTER;
    const content = visible * globals.timelineZoom;
    globals.timelineOffset = Math.min(0, Math.max(visible - content, globals.timelineOffset));
}

/** Zoom around a canvas x position, keeping the frame under it in place. */
export function zoomTimeline(factor: number, aroundX = GUTTER + (cssWidth() - GUTTER) / 2): void {
    if (!globals.frames.length) return;
    const maxZoom = Math.max(1, (MAX_ZOOM_FRAME_PX * globals.frames.length) / Math.max(1, cssWidth() - GUTTER));
    const next = Math.max(1, Math.min(maxZoom, globals.timelineZoom * factor));
    const anchor = aroundX - GUTTER;
    globals.timelineOffset = anchor - ((anchor - globals.timelineOffset) * next) / globals.timelineZoom;
    globals.timelineZoom = next;
    clampOffset();
    drawTimeline();
}

/** Scroll so the playhead stays in view while it moves. */
function follow(): void {
    const x = xOf(globals.currentFrameIndex);
    const width = cssWidth();
    if (x < GUTTER || x + frameWidth() > width) {
        globals.timelineOffset -= x - GUTTER - (width - GUTTER) / 3;
        clampOffset();
    }
}

/** The labels with a row: every label that appears in the video, in project order. */
function rows(): string[] {
    const present = new Set(globals.annotationMap.flatMap(frame => frame.map(a => a.label)));
    return Object.keys(globals.classColors).filter(label => present.has(label));
}

export function resizeTimelineCanvas(): void {
    const canvas = globals.tlCanvas;
    if (!canvas) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(canvas.clientWidth * ratio);
    canvas.height = Math.round(canvas.clientHeight * ratio);
    clampOffset();
    drawTimeline();
}

/** A ruler step, in frames, that keeps labels at least ~70 px apart. */
function rulerStep(): number {
    const seconds = [1, 2, 5, 10, 15, 30, 60, 120, 300];
    const fps = globals.fps;
    const frames = [1, 2, 5, 10, ...seconds.map(s => Math.round(s * fps))];
    return frames.find(step => step * frameWidth() >= 70) ?? frames[frames.length - 1];
}

function drawRow(ctx: CanvasRenderingContext2D, label: string, y: number, right: number): void {
    const colour = globals.classColors[label] || '#94a3b8';
    const width = frameWidth();
    const has = (frame: Annotation[], tracked: boolean) =>
        frame.some(a => a.label === label && a.isPreannotation === tracked);
    // Tracked spans as bars, merged across consecutive frames.
    ctx.fillStyle = colour + '55';
    let runStart = -1;
    globals.annotationMap.forEach((frame, i) => {
        const tracked = has(frame, true);
        if (tracked && runStart < 0) runStart = i;
        const last = i === globals.annotationMap.length - 1;
        if (runStart >= 0 && (!tracked || last)) {
            const end = tracked && last ? i + 1 : i;
            const x0 = Math.max(GUTTER, xOf(runStart));
            const x1 = Math.min(right, xOf(end));
            if (x1 > x0) ctx.fillRect(x0, y + 4, Math.max(1, x1 - x0), ROW - 8);
            runStart = -1;
        }
    });
    // Keyframes as diamonds on top.
    ctx.fillStyle = colour;
    ctx.strokeStyle = theme('--vf-surface') || '#fff';
    ctx.lineWidth = 1;
    const size = 5;
    globals.annotationMap.forEach((frame, i) => {
        if (!has(frame, false)) return;
        const cx = xOf(i) + width / 2;
        if (cx < GUTTER || cx > right) return;
        const cy = y + ROW / 2;
        ctx.beginPath();
        ctx.moveTo(cx, cy - size);
        ctx.lineTo(cx + size, cy);
        ctx.lineTo(cx, cy + size);
        ctx.lineTo(cx - size, cy);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
    });
}

export function drawTimeline(): void {
    const canvas = globals.tlCanvas;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !ctx) return;
    const ratio = canvas.width / Math.max(1, canvas.clientWidth);
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    if (!globals.frames.length) return;

    const ink3 = theme('--vf-ink-3');
    const line = theme('--vf-line');
    const accent = theme('--vf-accent');
    const fw = frameWidth();
    ctx.font = '500 11px Inter, system-ui, sans-serif';
    ctx.textBaseline = 'middle';

    // Ruler: a label every `step` frames, a tick per frame once they are wide enough.
    ctx.fillStyle = theme('--vf-surface-2');
    ctx.fillRect(GUTTER, 0, width - GUTTER, RULER);
    const step = rulerStep();
    const first = Math.max(0, indexAt(GUTTER));
    const last = indexAt(width);
    ctx.strokeStyle = line;
    ctx.lineWidth = 1;
    if (fw >= 6) {
        ctx.beginPath();
        for (let i = first; i <= last; i++) {
            const x = Math.round(xOf(i)) + 0.5;
            ctx.moveTo(x, RULER - 4);
            ctx.lineTo(x, RULER);
        }
        ctx.stroke();
    }
    ctx.fillStyle = ink3;
    ctx.strokeStyle = theme('--vf-line-strong');
    ctx.beginPath();
    for (let i = Math.floor(first / step) * step; i <= last; i += step) {
        const x = Math.round(xOf(i)) + 0.5;
        if (x < GUTTER) continue;
        ctx.moveTo(x, 6);
        ctx.lineTo(x, height);
        const frame = globals.frames[i]?.frame_number ?? i;
        const text = step < globals.fps ? `${frame}` : formatTime(frame / globals.fps);
        ctx.fillText(text, x + 4, RULER / 2);
    }
    ctx.globalAlpha = 0.5;
    ctx.stroke();
    ctx.globalAlpha = 1;
    // The target_fps sampling plan: the frames meant to be annotated.
    ctx.fillStyle = accent;
    for (let i = first; i <= last; i++) {
        if (!globals.frames[i]?.subsampled) continue;
        ctx.beginPath();
        ctx.arc(xOf(i), RULER - 3, 1.75, 0, 2 * Math.PI);
        ctx.fill();
    }

    // Label rows with their names in the gutter.
    const labels = rows();
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, RULER, width, height - RULER);
    ctx.clip();
    labels.forEach((label, r) => {
        const y = RULER + 4 + r * ROW;
        ctx.fillStyle = globals.classColors[label] || '#94a3b8';
        ctx.beginPath();
        ctx.arc(14, y + ROW / 2, 4, 0, 2 * Math.PI);
        ctx.fill();
        ctx.fillStyle = theme('--vf-ink-2');
        ctx.fillText(label.length > 12 ? `${label.slice(0, 11)}…` : label, 24, y + ROW / 2);
        ctx.save();
        ctx.beginPath();
        ctx.rect(GUTTER, y, width - GUTTER, ROW);
        ctx.clip();
        drawRow(ctx, label, y, width);
        ctx.restore();
    });
    if (!labels.length) {
        ctx.fillStyle = theme('--vf-ink-4');
        ctx.fillText('Draw a box on a frame to make a keyframe; its track shows here.', GUTTER + 10, RULER + 22);
    }
    ctx.restore();

    // The selected range.
    const range = globals.selectedRange;
    if (range) {
        const x0 = Math.max(GUTTER, xOf(range.start));
        const x1 = Math.min(width, xOf(range.end + 1));
        if (x1 > x0) {
            ctx.fillStyle = accent + '1f';
            ctx.fillRect(x0, 0, x1 - x0, height);
            ctx.fillStyle = accent;
            ctx.fillRect(x0, 0, x1 - x0, 3);
        }
    }

    // Gutter edge, then the playhead on top of everything.
    ctx.fillStyle = line;
    ctx.fillRect(GUTTER - 1, 0, 1, height);
    const px = xOf(globals.currentFrameIndex) + fw / 2;
    if (px >= GUTTER && px <= width) {
        ctx.fillStyle = accent;
        ctx.fillRect(Math.round(px) - 1, 0, 2, height);
        ctx.beginPath();
        ctx.moveTo(px - 6, 0);
        ctx.lineTo(px + 6, 0);
        ctx.lineTo(px, 8);
        ctx.closePath();
        ctx.fill();
    }
}

/** Redraw after the shown frame changed, scrolling to keep it in view. */
export function updatePlayhead(): void {
    follow();
    drawTimeline();
}

export function setupTimelineEventListeners(hooks: TimelineHooks): void {
    const canvas = globals.tlCanvas;
    if (!canvas) return;
    let selecting: number | null = null;
    let scrubbing = false;

    const xOfEvent = (e: MouseEvent) => e.clientX - canvas.getBoundingClientRect().left;

    canvas.addEventListener('contextmenu', e => e.preventDefault());
    canvas.addEventListener('pointerdown', e => {
        if (!globals.frames.length) return;
        const x = xOfEvent(e);
        if (x < GUTTER) return;
        canvas.setPointerCapture(e.pointerId);
        const index = indexAt(x);
        if (e.button === 0 && e.shiftKey) {
            selecting = index;
            globals.selectedRange = { start: index, end: index };
            drawTimeline();
        } else if (e.button === 0) {
            scrubbing = true;
            hooks.seek(index, false);
        }
    });
    canvas.addEventListener('pointermove', e => {
        if (selecting === null && !scrubbing) return;
        const index = indexAt(xOfEvent(e));
        if (selecting !== null) {
            globals.selectedRange = { start: Math.min(selecting, index), end: Math.max(selecting, index) };
            drawTimeline();
        } else if (index !== globals.currentFrameIndex) {
            hooks.seek(index, true);
        }
    });
    const release = () => {
        if (selecting !== null) {
            const range = globals.selectedRange;
            // A click without a drag clears the range rather than selecting one frame.
            if (range && range.start === range.end) globals.selectedRange = null;
            hooks.rangeChanged();
        }
        // A drag may have landed near the frame rather than on it: settle exactly.
        if (scrubbing) hooks.seek(globals.currentFrameIndex, false);
        selecting = null;
        scrubbing = false;
    };
    canvas.addEventListener('pointerup', release);
    canvas.addEventListener('pointercancel', release);

    canvas.addEventListener('wheel', e => {
        e.preventDefault();
        if (e.ctrlKey || e.metaKey) {
            zoomTimeline(e.deltaY < 0 ? 1.2 : 1 / 1.2, xOfEvent(e));
        } else {
            globals.timelineOffset -= e.deltaX || e.deltaY;
            clampOffset();
            drawTimeline();
        }
    }, { passive: false });

    canvas.addEventListener('dblclick', () => {
        globals.timelineZoom = 1;
        globals.timelineOffset = 0;
        drawTimeline();
    });
}
