/**
 * The timeline under the video: a time ruler, a row per persistent track
 * (keyframes as diamonds, tracked spans as bars) with one lane per attribute
 * (per-track bars and per-frame coloured segments whose boundaries drag), the
 * selected range and the playhead. Drawn on one canvas in CSS pixels.
 */
import { inkOn } from './color.js';
import { attributeText } from './videoTracks.js';
import {
    selectTimelineItem, timelineEvents, timelinePendingStart, timelineSchema, timelineSegments, timelineSelection,
} from './timelineItems.js';
import { globals, trackById, videoSchema } from './video_globals.js';
import { formatTime } from './video_utils.js';
import type { Annotation, AttributeDef, TimestampedEvent } from './types.js';

const RULER = 22;
const GUTTER = 104;
const ROW = 18;
const LANE = 15;
const ITEM_LANE = 22;
const MAX_ZOOM_FRAME_PX = 40;
const PALETTE = ['#2563eb', '#0e7490', '#d97706', '#65a30d', '#7c3aed', '#db2777', '#475569', '#b45309'];

export interface AttributeMoved {
    trackId: number;
    key: string;
    value: unknown;
    previousValue: unknown;
    fromFrame: number;
    oldFrame: number;
}

/** What the timeline asks of the editor. */
export interface TimelineHooks {
    /** Show the frame at this index; `scrubbing` while a drag is still moving. */
    seek(index: number, scrubbing: boolean): void;
    /** The selected range changed. */
    rangeChanged(): void;
    /** A per-frame attribute boundary was dragged to a new frame. */
    attributeMoved?(change: AttributeMoved): void;
}

export interface LaneSegment {
    /** Frame index where the value starts. */
    start: number;
    /** Frame index where it ends (exclusive). */
    end: number;
    value: unknown;
}

export interface AttributeLane {
    trackId: number;
    key: string;
    scope: 'track' | 'frame';
    defn: AttributeDef;
    y: number;
    height: number;
    spanStart: number;
    spanEnd: number;
    /** Frame indices where the track has an annotation (valid targets and values). */
    frames: number[];
    segments: LaneSegment[];
}

export interface TrackTimelineRow {
    key: string;
    trackId: number | null;
    label: string;
    kind: string;
    trackNumber: number | null;
    y: number;
    height: number;
    frames: Map<number, Annotation[]>;
    lanes: AttributeLane[];
}

export interface TimelineItemRow {
    task: string;
    kind: 'event' | 'segment';
    name: string;
    y: number;
    height: number;
}

export interface TimelineLayout {
    rows: TrackTimelineRow[];
    itemRows: TimelineItemRow[];
    height: number;
}

interface DragBoundary {
    trackId: number;
    key: string;
    segIndex: number;
    previewStart: number;
    lane: AttributeLane;
}

let dragPreview: DragBoundary | null = null;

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

/** The zoom that gives each frame all the room it needs; a short video has it from the start. */
const maxTimelineZoom = (): number =>
    Math.max(1, (MAX_ZOOM_FRAME_PX * globals.frames.length) / Math.max(1, cssWidth() - GUTTER));

export const canZoomTimelineIn = (): boolean => globals.timelineZoom < maxTimelineZoom();
export const canZoomTimelineOut = (): boolean => globals.timelineZoom > 1;

/** Zoom around a canvas x position, keeping the frame under it in place. */
export function zoomTimeline(factor: number, aroundX = GUTTER + (cssWidth() - GUTTER) / 2): void {
    if (!globals.frames.length) return;
    const next = Math.max(1, Math.min(maxTimelineZoom(), globals.timelineZoom * factor));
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

function sameValue(a: unknown, b: unknown): boolean {
    return JSON.stringify(a) === JSON.stringify(b);
}

function frameSegments(
    row: TrackTimelineRow,
    key: string,
    spanStart: number,
    spanEnd: number,
): LaneSegment[] {
    const segments: LaneSegment[] = [];
    let current: unknown = undefined;
    let has = false;
    for (let index = spanStart; index <= spanEnd; index++) {
        const group = row.frames.get(index) ?? [];
        const chosen = group.find(annotation => !annotation.isPreannotation) ?? group[0];
        if (chosen) {
            const attrs = chosen.attributes ?? {};
            if (Object.prototype.hasOwnProperty.call(attrs, key)) {
                current = attrs[key];
                has = true;
            } else if (!chosen.isPreannotation) {
                current = undefined;
                has = true;
            }
        }
        const atStart = index === spanStart;
        if (!atStart && has && !sameValue(current, segments[segments.length - 1]?.value)) {
            segments[segments.length - 1].end = index;
            segments.push({ start: index, end: spanEnd + 1, value: current });
        } else if (atStart) {
            segments.push({ start: spanStart, end: spanEnd + 1, value: current });
        }
    }
    if (!segments.length) segments.push({ start: spanStart, end: spanEnd + 1, value: undefined });
    return segments;
}

function laneColour(defn: AttributeDef, value: unknown): string {
    if (value === undefined || value === null || value === '') return '';
    if (defn.options?.length && typeof value === 'string') {
        const index = defn.options.indexOf(value);
        if (index >= 0) return PALETTE[index % PALETTE.length];
    }
    const text = attributeText(value);
    let hash = 0;
    for (let i = 0; i < text.length; i++) hash = (hash * 31 + text.charCodeAt(i)) % 997;
    return PALETTE[hash % PALETTE.length];
}

/** Build the rows and attribute lanes from the frame map and loaded tracks. */
export function timelineLayout(): TimelineLayout {
    const groups = new Map<string, TrackTimelineRow>();
    globals.annotationMap.forEach((frame, index) => {
        for (const annotation of frame) {
            const key = annotation.track_id != null ? `t${annotation.track_id}` : `l${annotation.label}:${annotation.type}`;
            let row = groups.get(key);
            if (!row) {
                const track = trackById(annotation.track_id);
                const siblings = track ? globals.tracks.filter(candidate => candidate.label === track.label) : [];
                row = {
                    key,
                    trackId: annotation.track_id ?? null,
                    label: annotation.label,
                    kind: annotation.type,
                    trackNumber: track ? siblings.findIndex(candidate => candidate.id === track.id) + 1 : null,
                    y: 0,
                    height: ROW,
                    frames: new Map(),
                    lanes: [],
                };
                groups.set(key, row);
            }
            const at = row.frames.get(index) ?? [];
            at.push(annotation);
            row.frames.set(index, at);
        }
    });
    const rows = [...groups.values()];
    rows.sort((a, b) => {
        const firstA = Math.min(...a.frames.keys());
        const firstB = Math.min(...b.frames.keys());
        if (firstA !== firstB) return firstA - firstB;
        return a.label.localeCompare(b.label);
    });
    let y = RULER + 4;
    for (const row of rows) {
        row.y = y;
        const indices = [...row.frames.keys()];
        const spanStart = Math.min(...indices);
        const spanEnd = Math.max(...indices);
        const schema = videoSchema(row.label);
        const defs = schema?.attributes ?? [];
        const track = trackById(row.trackId);
        for (const defn of defs) {
            if (row.trackId == null) continue;
            const scope = defn.scope === 'track' ? 'track' : 'frame';
            const segments: LaneSegment[] = scope === 'track'
                ? [{ start: spanStart, end: spanEnd + 1, value: track?.attributes?.[defn.key] }]
                : frameSegments(row, defn.key, spanStart, spanEnd);
            const lane: AttributeLane = {
                trackId: row.trackId,
                key: defn.key,
                scope,
                defn,
                y: y + ROW + row.lanes.length * LANE,
                height: LANE,
                spanStart,
                spanEnd,
                frames: indices.sort((a, b) => a - b),
                segments,
            };
            row.lanes.push(lane);
        }
        row.height = ROW + row.lanes.length * LANE;
        y += row.height;
    }
    const itemRows: TimelineItemRow[] = [];
    for (const task of timelineSchema()?.tasks ?? []) {
        if (task.type !== 'event' && task.type !== 'segment') continue;
        y += 4;
        itemRows.push({ task: task.key, kind: task.type, name: task.name ?? task.key, y, height: ITEM_LANE });
        y += ITEM_LANE;
    }
    return { rows, itemRows, height: y + 6 };
}

/** The visible lane boundaries, for tests and keyboard navigation. */
export function laneBoundaries(): Array<{
    trackId: number; key: string; segIndex: number; frameIndex: number; frameNumber: number; x: number; y: number;
}> {
    const layout = timelineLayout();
    const out: Array<{
        trackId: number; key: string; segIndex: number; frameIndex: number;
        frameNumber: number; x: number; y: number;
    }> = [];
    for (const row of layout.rows) {
        for (const lane of row.lanes) {
            if (lane.scope !== 'frame') continue;
            lane.segments.forEach((segment, segIndex) => {
                if (segIndex === 0) return;
                const frame = globals.frames[segment.start];
                if (!frame) return;
                out.push({
                    trackId: lane.trackId,
                    key: lane.key,
                    segIndex,
                    frameIndex: segment.start,
                    frameNumber: frame.frame_number,
                    x: xOf(segment.start),
                    y: lane.y + lane.height / 2,
                });
            });
        }
    }
    return out;
}

function fitCanvas(layout: TimelineLayout): { width: number; height: number; ratio: number } | null {
    const canvas = globals.tlCanvas;
    if (!canvas) return null;
    const host = canvas.parentElement;
    const needed = Math.max(132, Math.min(440, layout.height));
    if (host && Math.abs(host.getBoundingClientRect().height - needed) > 1) {
        host.style.height = `${needed}px`;
    }
    const ratio = window.devicePixelRatio || 1;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    const backingW = Math.round(width * ratio);
    const backingH = Math.round(height * ratio);
    if (canvas.width !== backingW || canvas.height !== backingH) {
        canvas.width = backingW;
        canvas.height = backingH;
    }
    return { width, height, ratio };
}

export function resizeTimelineCanvas(): void {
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

function segmentsShown(lane: AttributeLane): LaneSegment[] {
    if (!dragPreview || dragPreview.trackId !== lane.trackId || dragPreview.key !== lane.key
        || lane.scope !== 'frame') {
        return lane.segments;
    }
    const k = dragPreview.segIndex;
    const nextStart = dragPreview.previewStart;
    const segments = lane.segments.map(segment => ({ ...segment }));
    if (k <= 0 || k >= segments.length) return segments;
    segments[k - 1].end = nextStart;
    segments[k].start = nextStart;
    return segments;
}

function drawRow(
    ctx: CanvasRenderingContext2D,
    row: TrackTimelineRow,
    right: number,
    fw: number,
): void {
    const colour = globals.classColors[row.label] || '#94a3b8';
    const width = fw;
    const has = (index: number, tracked: boolean) => (row.frames.get(index) ?? []).some(
        annotation => annotation.isPreannotation === tracked,
    );
    // Tracked spans as bars, merged across consecutive frames.
    ctx.fillStyle = colour + '55';
    let runStart = -1;
    for (let i = 0; i <= globals.annotationMap.length; i++) {
        const tracked = i < globals.annotationMap.length && has(i, true);
        if (tracked && runStart < 0) runStart = i;
        const last = i === globals.annotationMap.length - 1;
        if (runStart >= 0 && (!tracked || last)) {
            const end = tracked && last ? i + 1 : i;
            const x0 = Math.max(GUTTER, xOf(runStart));
            const x1 = Math.min(right, xOf(end));
            if (x1 > x0) ctx.fillRect(x0, row.y + 4, Math.max(1, x1 - x0), ROW - 8);
            runStart = -1;
        }
    }
    // Keyframes as diamonds on top.
    ctx.fillStyle = colour;
    ctx.strokeStyle = theme('--vf-surface') || '#fff';
    ctx.lineWidth = 1;
    const size = 5;
    for (const index of [...row.frames.keys()].sort((a, b) => a - b)) {
        if (!has(index, false)) continue;
        const cx = xOf(index) + width / 2;
        if (cx < GUTTER || cx > right) continue;
        const cy = row.y + ROW / 2;
        ctx.beginPath();
        ctx.moveTo(cx, cy - size);
        ctx.lineTo(cx + size, cy);
        ctx.lineTo(cx, cy + size);
        ctx.lineTo(cx - size, cy);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
    }
}

function itemFrameIndex(frameNumber: number): number {
    if (!globals.frames.length) return 0;
    let best = 0;
    let distance = Infinity;
    globals.frames.forEach((frame, index) => {
        const delta = Math.abs(frame.frame_number - frameNumber);
        if (delta < distance) {
            distance = delta;
            best = index;
        }
    });
    return best;
}

function itemColour(label: string): string {
    if (globals.classColors[label]) return globals.classColors[label];
    let hash = 0;
    for (let i = 0; i < label.length; i++) hash = (hash * 31 + label.charCodeAt(i)) % 997;
    return PALETTE[hash % PALETTE.length];
}

function itemsOf(task: string, kind: 'event' | 'segment'): TimestampedEvent[] {
    const list = kind === 'event' ? timelineEvents() : timelineSegments();
    return list
        .map((item, index) => ({ item, index }))
        .filter(({ item }) => item.task === task)
        .sort((a, b) => (a.item.frame - b.item.frame) || (a.index - b.index))
        .map(({ item }) => item);
}

function drawItemLanes(
    ctx: CanvasRenderingContext2D,
    layout: TimelineLayout,
    right: number,
    fw: number,
): void {
    const selection = timelineSelection();
    for (const row of layout.itemRows) {
        const top = row.y;
        const height = row.height;
        ctx.fillStyle = theme('--vf-surface-2');
        ctx.fillRect(GUTTER, top + 1, Math.max(0, right - GUTTER), height - 2);
        const items = itemsOf(row.task, row.kind);
        const events = row.kind === 'event' ? items : [];
        const segments = row.kind === 'segment' ? items : [];
        events.forEach((item, number) => {
            const index = itemFrameIndex(item.frame);
            const cx = xOf(index) + fw / 2;
            if (cx < GUTTER - 12 || cx > right + 12) return;
            const colour = itemColour(item.label);
            const cy = top + height / 2;
            const isSelected = selection?.kind === 'event' && timelineEvents()[selection.index] === item;
            ctx.beginPath();
            ctx.arc(cx, cy, isSelected ? 9 : 7, 0, Math.PI * 2);
            ctx.fillStyle = colour;
            ctx.fill();
            if (isSelected) {
                ctx.strokeStyle = theme('--vf-accent');
                ctx.lineWidth = 2.5;
                ctx.stroke();
            } else {
                ctx.strokeStyle = theme('--vf-surface') || '#fff';
                ctx.lineWidth = 1;
                ctx.stroke();
            }
            ctx.fillStyle = '#fff';
            ctx.font = '700 9px Inter, system-ui, sans-serif';
            ctx.textAlign = 'center';
            ctx.fillText(String(number + 1), cx, cy + 0.5);
            ctx.textAlign = 'left';
            ctx.fillStyle = theme('--vf-ink-2');
            ctx.font = `${isSelected ? '700' : '500'} 10px Inter, system-ui, sans-serif`;
            ctx.save();
            ctx.beginPath();
            ctx.rect(cx + 11, top, Math.max(0, right - cx - 12), height);
            ctx.clip();
            ctx.fillText(item.label, cx + 12, cy + 0.5);
            ctx.restore();
            ctx.font = '500 11px Inter, system-ui, sans-serif';
        });
        segments.forEach((item, number) => {
            const start = itemFrameIndex(item.frame);
            const end = Math.max(start + 1, itemFrameIndex(item.end_frame ?? item.frame + 1));
            const x0 = Math.max(GUTTER, xOf(start));
            const x1 = Math.min(right, xOf(end));
            if (x1 <= x0) return;
            const colour = itemColour(item.label);
            const barTop = top + 5;
            const barHeight = height - 10;
            const isSelected = selection?.kind === 'segment' && timelineSegments()[selection.index] === item;
            ctx.fillStyle = colour + 'cc';
            ctx.beginPath();
            ctx.roundRect(x0, barTop, Math.max(2, x1 - x0), barHeight, 4);
            ctx.fill();
            if (isSelected) {
                ctx.strokeStyle = theme('--vf-accent');
                ctx.lineWidth = 2;
                ctx.stroke();
            }
            ctx.save();
            ctx.beginPath();
            ctx.rect(x0 + 3, barTop, Math.max(0, x1 - x0 - 6), barHeight);
            ctx.clip();
            ctx.fillStyle = inkOn(colour);
            ctx.font = '600 10px Inter, system-ui, sans-serif';
            ctx.fillText(`${item.label} · ${number + 1}`, x0 + 5, top + height / 2);
            ctx.restore();
        });
    }
    const pending = timelinePendingStart();
    if (pending !== null) {
        const row = layout.itemRows.find((candidate) => candidate.kind === 'segment');
        if (row && globals.frames.length) {
            const start = itemFrameIndex(pending);
            const current = globals.currentFrameIndex;
            const x0 = xOf(Math.min(start, current));
            const x1 = Math.max(xOf(Math.max(start, current)) + fw, x0 + 6);
            ctx.fillStyle = theme('--vf-accent') + '33';
            ctx.fillRect(Math.max(GUTTER, x0), row.y + 5, Math.min(right, x1) - Math.max(GUTTER, x0), row.height - 10);
            ctx.strokeStyle = theme('--vf-accent');
            ctx.lineWidth = 1;
            ctx.strokeRect(Math.max(GUTTER, x0) + 0.5, row.y + 5.5, Math.max(1, Math.min(right, x1) - Math.max(GUTTER, x0)), row.height - 11);
        }
    }
}

function timelineHit(x: number, y: number, layout: TimelineLayout, fw: number): { kind: 'event' | 'segment'; index: number } | null {
    for (const row of layout.itemRows) {
        if (y < row.y || y > row.y + row.height) continue;
        if (row.kind === 'event') {
            const events = timelineEvents();
            let best: { kind: 'event'; index: number } | null = null;
            let bestDistance = 11;
            events.forEach((item, index) => {
                if (item.task !== row.task) return;
                const cx = xOf(itemFrameIndex(item.frame)) + fw / 2;
                const distance = Math.abs(x - cx);
                if (distance <= bestDistance) {
                    bestDistance = distance;
                    best = { kind: 'event', index };
                }
            });
            return best;
        }
        const segments = timelineSegments();
        let best: { kind: 'segment'; index: number } | null = null;
        let bestSpan = Infinity;
        segments.forEach((item, index) => {
            if (item.task !== row.task) return;
            const start = itemFrameIndex(item.frame);
            const end = Math.max(start + 1, itemFrameIndex(item.end_frame ?? item.frame + 1));
            const x0 = xOf(start) - 4;
            const x1 = xOf(end) + 4;
            if (x >= x0 && x <= x1) {
                const span = x1 - x0;
                if (span < bestSpan) {
                    bestSpan = span;
                    best = { kind: 'segment', index };
                }
            }
        });
        return best;
    }
    return null;
}

function drawLanes(
    ctx: CanvasRenderingContext2D,
    row: TrackTimelineRow,
    left: number,
    right: number,
): void {
    for (const lane of row.lanes) {
        const top = lane.y + 2;
        const height = lane.height - 4;
        ctx.fillStyle = theme('--vf-surface-2');
        ctx.fillRect(left, top, Math.max(0, right - left), height);
        for (const segment of segmentsShown(lane)) {
            const x0 = Math.max(left, xOf(segment.start));
            const x1 = Math.min(right, xOf(segment.end));
            if (x1 <= x0) continue;
            const colour = lane.scope === 'track'
                ? (segment.value === undefined ? '' : (globals.classColors[row.label] || '#64748b') + 'cc')
                : laneColour(lane.defn, segment.value);
            const text = attributeText(segment.value);
            if (colour) {
                ctx.fillStyle = colour;
                ctx.fillRect(x0, top, Math.max(1, x1 - x0), height);
            }
            if (text) {
                ctx.save();
                ctx.beginPath();
                ctx.rect(x0 + 4, top, Math.max(0, x1 - x0 - 8), height);
                ctx.clip();
                ctx.fillStyle = colour ? inkOn(colour) : theme('--vf-ink-3');
                ctx.font = '600 10px Inter, system-ui, sans-serif';
                ctx.fillText(text, x0 + 6, top + height / 2);
                ctx.restore();
            }
            if (lane.scope === 'frame' && segment.start > lane.spanStart) {
                const bx = Math.round(xOf(segment.start)) + 0.5;
                if (bx > left && bx < right) {
                    ctx.strokeStyle = theme('--vf-surface') || '#fff';
                    ctx.lineWidth = 2;
                    ctx.beginPath();
                    ctx.moveTo(bx, top);
                    ctx.lineTo(bx, top + height);
                    ctx.stroke();
                    ctx.fillStyle = theme('--vf-ink-2');
                    ctx.beginPath();
                    ctx.arc(bx, top + height / 2, 3, 0, Math.PI * 2);
                    ctx.fill();
                }
            }
        }
    }
}

export function drawTimeline(): void {
    const canvas = globals.tlCanvas;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !ctx) return;
    if (!globals.frames.length) {
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        return;
    }
    clampOffset();
    const layout = timelineLayout();
    const fitted = fitCanvas(layout);
    if (!fitted) return;
    const { width, height, ratio } = fitted;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);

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

    ctx.save();
    ctx.beginPath();
    ctx.rect(0, RULER, width, height - RULER);
    ctx.clip();
    for (const row of layout.rows) {
        const colour = globals.classColors[row.label] || '#94a3b8';
        const kindName = row.kind === 'keypoints' ? 'skeleton' : row.kind === 'rect' ? 'box' : row.kind;
        const name = `${row.label}${row.trackNumber ? ` #${row.trackNumber}` : ''} · ${kindName}`;
        ctx.fillStyle = colour;
        ctx.beginPath();
        ctx.arc(14, row.y + ROW / 2, 4, 0, 2 * Math.PI);
        ctx.fill();
        ctx.fillStyle = theme('--vf-ink-2');
        ctx.font = '600 11px Inter, system-ui, sans-serif';
        const short = row.trackNumber ? `${row.label} #${row.trackNumber}` : row.label;
        const rowTitle = ctx.measureText(name).width <= GUTTER - 30 ? name : short;
        ctx.fillText(rowTitle, 24, row.y + ROW / 2);
        ctx.font = '500 10px Inter, system-ui, sans-serif';
        for (const lane of row.lanes) {
            ctx.fillStyle = theme('--vf-ink-3');
            const full = `${lane.key} · per ${lane.scope}`;
            let label = full;
            if (ctx.measureText(full).width > GUTTER - 30) label = lane.key;
            if (ctx.measureText(label).width > GUTTER - 30) label = `${label.slice(0, 8)}…`;
            ctx.fillText(label, 24, lane.y + lane.height / 2);
        }
        ctx.save();
        ctx.beginPath();
        ctx.rect(GUTTER, row.y, width - GUTTER, row.height);
        ctx.clip();
        drawRow(ctx, row, width, fw);
        drawLanes(ctx, row, GUTTER, width);
        ctx.restore();
    }
    for (const row of layout.itemRows) {
        ctx.fillStyle = theme('--vf-ink-2');
        ctx.font = '600 11px Inter, system-ui, sans-serif';
        const icon = row.kind === 'event' ? '◆' : '▬';
        const title = `${icon} ${row.name} · ${row.kind}`;
        const short = ctx.measureText(title).width <= GUTTER - 24 ? title : row.name;
        ctx.fillText(short, 12, row.y + row.height / 2);
    }
    ctx.save();
    ctx.beginPath();
    ctx.rect(GUTTER, RULER, width - GUTTER, height - RULER);
    ctx.clip();
    drawItemLanes(ctx, layout, width, fw);
    ctx.restore();
    if (!layout.rows.length && !layout.itemRows.length) {
        ctx.fillStyle = theme('--vf-ink-4');
        ctx.font = '500 11px Inter, system-ui, sans-serif';
        ctx.fillText('Draw a shape on a frame to make a keyframe; its track shows here.', GUTTER + 10, RULER + 22);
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

function boundaryAt(x: number, y: number, layout: TimelineLayout): DragBoundary | null {
    for (const row of layout.rows) {
        for (const lane of row.lanes) {
            if (lane.scope !== 'frame') continue;
            if (y < lane.y || y > lane.y + lane.height) continue;
            for (let index = 1; index < lane.segments.length; index++) {
                const segment = lane.segments[index];
                if (segment.start <= lane.spanStart) continue;
                if (Math.abs(xOf(segment.start) - x) <= 7) {
                    return {
                        trackId: lane.trackId,
                        key: lane.key,
                        segIndex: index,
                        previewStart: segment.start,
                        lane,
                    };
                }
            }
        }
    }
    return null;
}

export function setupTimelineEventListeners(hooks: TimelineHooks): void {
    const canvas = globals.tlCanvas;
    if (!canvas) return;
    let selecting: number | null = null;
    let scrubbing = false;
    let dragging: DragBoundary | null = null;
    let dragged = false;

    const xOfEvent = (e: MouseEvent) => e.clientX - canvas.getBoundingClientRect().left;
    const yOfEvent = (e: MouseEvent) => e.clientY - canvas.getBoundingClientRect().top;

    canvas.addEventListener('contextmenu', e => e.preventDefault());
    canvas.addEventListener('pointerdown', e => {
        if (!globals.frames.length) return;
        const x = xOfEvent(e);
        const y = yOfEvent(e);
        if (x < GUTTER) return;
        if (e.button === 0 && !e.shiftKey) {
            const layout = timelineLayout();
            const found = boundaryAt(x, y, layout);
            if (found) {
                canvas.setPointerCapture(e.pointerId);
                dragging = found;
                dragged = false;
                dragPreview = found;
                drawTimeline();
                return;
            }
            const hitItem = timelineHit(x, y, layout, frameWidth());
            if (hitItem) {
                selectTimelineItem(hitItem.kind, hitItem.index);
                return;
            }
        }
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
        if (dragging) {
            const x = xOfEvent(e);
            const target = indexAt(x);
            const segments = dragging.lane.segments;
            const min = segments[dragging.segIndex - 1].start + 1;
            const max = dragging.segIndex + 1 < segments.length
                ? segments[dragging.segIndex + 1].start
                : dragging.lane.spanEnd;
            const clamped = Math.max(min, Math.min(max, target));
            const valid = dragging.lane.frames.filter(frame => frame >= min && frame <= max);
            const next = valid.length
                ? valid.reduce((best, frame) => (
                    Math.abs(frame - clamped) < Math.abs(best - clamped) ? frame : best
                ), valid[0])
                : dragging.previewStart;
            if (next !== dragging.previewStart) {
                dragging.previewStart = next;
                dragged = true;
                drawTimeline();
            }
            return;
        }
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
        if (dragging) {
            const finished = dragging;
            dragging = null;
            dragPreview = null;
            if (dragged) {
                const oldStart = finished.lane.segments[finished.segIndex].start;
                const newStart = finished.previewStart;
                if (newStart !== oldStart) {
                    const previous = finished.lane.segments[finished.segIndex - 1];
                    const oldFrame = globals.frames[oldStart]?.frame_number ?? oldStart;
                    const newFrame = globals.frames[newStart]?.frame_number ?? newStart;
                    hooks.attributeMoved?.({
                        trackId: finished.trackId,
                        key: finished.key,
                        value: finished.lane.segments[finished.segIndex].value,
                        previousValue: previous.value,
                        fromFrame: newFrame,
                        oldFrame,
                    });
                }
            }
            drawTimeline();
        }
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
        dragged = false;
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
