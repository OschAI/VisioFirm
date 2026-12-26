/**
 * Drawing the timeline: a ruler, the rows, the selected range and the playhead.
 * All but the playhead is kept on a canvas of its own, so that playing, which
 * moves nothing else, copies it.
 */
import { contextOf } from '../../core/canvas.js';
import { requireId } from '../../core/dom.js';
import { segmentBegun } from '../items/store.js';
import { clip, frameNumber, indexOf, secondsOf } from '../state/clip.js';
import { inView } from '../state/frames.js';
import { range } from '../state/range.js';
import { refusedFrames } from '../state/refused.js';
import { timelineLayout, RULER, type Layout } from './layout.js';
import { drawMarks } from './marks.js';
import { showNames } from './names.js';
import { GUTTER, canvas, frameWidth, indexAt, scale, xOf } from './scale.js';
import { FONT, theme } from './theme.js';
import { drawRow } from './tracks.js';

/** The least and the most the timeline takes, whatever is on it: the picture keeps the most of the window. */
const [LEAST, MOST] = [132, 440];
const SHARE = 0.36;
/** Labels of the ruler are at least about this far apart. */
const LABEL_ROOM = 70;

const host = canvas.parentElement ?? requireId('timeline-canvas');
const shownCtx = contextOf(canvas);
const kept = document.createElement('canvas');
const ctx = contextOf(kept);
let height = 0;

/** As fine as the screen is now, and as high as the rows need. */
function fit(layout: Layout): number {
    const wanted = Math.round(Math.max(LEAST, Math.min(MOST, window.innerHeight * SHARE, layout.height)));
    if (wanted !== height) {
        height = wanted;
        host.style.height = `${height}px`;
    }
    const ratio = window.devicePixelRatio || 1;
    const [across, down] = [Math.round(scale.width * ratio), Math.round(height * ratio)];
    for (const each of [canvas, kept]) {
        if (each.width === across && each.height === down) continue;
        each.width = across;
        each.height = down;
    }
    return ratio;
}

/** A step of the ruler, in frames. */
function rulerStep(): number {
    const seconds = [1, 2, 5, 10, 15, 30, 60, 120, 300].map((each) => Math.round(each * clip.fps));
    const steps = [1, 2, 5, 10, ...seconds];
    return steps.find((step) => step * frameWidth() >= LABEL_ROOM) ?? steps[steps.length - 1];
}

function timeText(seconds: number): string {
    const parts = [Math.floor(seconds / 60), Math.floor(seconds % 60)];
    return parts.map((part) => String(part).padStart(2, '0')).join(':');
}

/** A label every step, a tick per frame once they are wide enough, and a dot at each frame the sampling plan means to be annotated. */
function drawRuler(): void {
    ctx.fillStyle = theme.surface2;
    ctx.fillRect(GUTTER, 0, scale.width - GUTTER, RULER);
    const [first, last] = [indexAt(GUTTER), indexAt(scale.width)];
    if (frameWidth() >= 6) {
        ctx.strokeStyle = theme.line;
        ctx.lineWidth = 1;
        ctx.beginPath();
        for (let index = first; index <= last; index++) {
            const x = Math.round(xOf(index)) + 0.5;
            ctx.moveTo(x, RULER - 4);
            ctx.lineTo(x, RULER);
        }
        ctx.stroke();
    }
    const step = rulerStep();
    ctx.fillStyle = theme.ink3;
    ctx.strokeStyle = theme.strongLine;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let index = Math.floor(first / step) * step; index <= last; index += step) {
        const x = Math.round(xOf(index)) + 0.5;
        if (x < GUTTER) continue;
        ctx.moveTo(x, 6);
        ctx.lineTo(x, height);
        const frame = frameNumber(index);
        ctx.fillText(step < clip.fps ? `${frame}` : timeText(secondsOf(index)), x + 4, RULER / 2);
    }
    ctx.globalAlpha = 0.5;
    ctx.stroke();
    ctx.globalAlpha = 1;
    ctx.fillStyle = theme.accent;
    for (let index = first; index <= last; index++) {
        if (!clip.frames[index]?.subsampled) continue;
        ctx.beginPath();
        ctx.arc(xOf(index), RULER - 3, 1.75, 0, 2 * Math.PI);
        ctx.fill();
    }
}

/** A flag on the ruler at each frame that the server refused. */
function drawRefused(): void {
    ctx.fillStyle = theme.danger;
    for (const number of refusedFrames().keys()) {
        const x = Math.round(xOf(indexOf(number) ?? 0) + frameWidth() / 2);
        if (x < GUTTER || x > scale.width) continue;
        ctx.fillRect(x - 1, 1, 2, RULER - 2);
        ctx.beginPath();
        ctx.moveTo(x, 1);
        ctx.lineTo(x + 10, 5);
        ctx.lineTo(x, 9);
        ctx.fill();
    }
}

/** Draw rows where they are, below the ruler, as far down as they are scrolled. */
function amongRows(draw: () => void): void {
    ctx.save();
    ctx.beginPath();
    ctx.rect(GUTTER, RULER, scale.width - GUTTER, height - RULER);
    ctx.clip();
    ctx.translate(0, -scale.top);
    draw();
    ctx.restore();
}

function drawRange(): void {
    const { selected } = range;
    if (!selected) return;
    const [left, right] = [Math.max(GUTTER, xOf(selected.start)), Math.min(scale.width, xOf(selected.end + 1))];
    if (right <= left) return;
    ctx.fillStyle = `${theme.accent}1f`;
    ctx.fillRect(left, 0, right - left, height);
    ctx.fillStyle = theme.accent;
    ctx.fillRect(left, 0, right - left, 3);
}

/** All but the playhead, on the canvas that is kept. */
function drawRows(): void {
    const layout = timelineLayout();
    const ratio = fit(layout);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, scale.width, height);
    ctx.font = `500 11px ${FONT}`;
    ctx.textBaseline = 'middle';
    drawRuler();
    showNames(layout);
    amongRows(() => {
        for (const row of layout.rows) {
            if (row.y < scale.top + height && row.y + row.height > scale.top + RULER) drawRow(ctx, row);
        }
        drawMarks(ctx, layout);
        if (layout.rows.length || layout.itemRows.length) return;
        ctx.fillStyle = theme.ink4;
        ctx.font = `500 11px ${FONT}`;
        ctx.fillText('Draw a shape on a frame to make a keyframe; its track shows here.', GUTTER + 10, RULER + 22);
    });
    drawRange();
    drawRefused();
    ctx.fillStyle = theme.line;
    ctx.fillRect(GUTTER - 1, 0, 1, height);
}

function drawPlayhead(): void {
    const x = xOf(inView.index) + frameWidth() / 2;
    if (x < GUTTER || x > scale.width) return;
    const ratio = window.devicePixelRatio || 1;
    shownCtx.setTransform(ratio, 0, 0, ratio, 0, 0);
    shownCtx.fillStyle = theme.accent;
    shownCtx.fillRect(Math.round(x) - 1, 0, 2, height);
    shownCtx.beginPath();
    shownCtx.moveTo(x - 6, 0);
    shownCtx.lineTo(x + 6, 0);
    shownCtx.lineTo(x, 8);
    shownCtx.closePath();
    shownCtx.fill();
}

/** `onlyPlayhead`: nothing else changed since it was last drawn. */
export function drawTimeline(onlyPlayhead: boolean): void {
    const empty = !clip.frames.length;
    // The segment whose key is held ends at the playhead.
    if (!empty && (!onlyPlayhead || segmentBegun() !== null)) drawRows();
    shownCtx.setTransform(1, 0, 0, 1, 0, 0);
    shownCtx.clearRect(0, 0, canvas.width, canvas.height);
    if (empty) return;
    shownCtx.drawImage(kept, 0, 0);
    drawPlayhead();
}
