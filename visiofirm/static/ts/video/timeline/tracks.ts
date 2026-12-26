/** The rows of the tracks: their keyframes and tracked spans, and the lanes of their attributes. */
import { inkOn } from '../../core/colour.js';
import { attributeText } from '../tracks.js';
import { colourOf } from '../state/page.js';
import { movedLane } from './boundary.js';
import { ROW, type AttributeLane, type LaneSegment, type TrackRow } from './layout.js';
import { GUTTER, frameWidth, indexAt, scale, xOf } from './scale.js';
import { FONT, theme, valueColour } from './theme.js';

/** Half the width of a keyframe's diamond. */
const DIAMOND = 5;

type Ctx = CanvasRenderingContext2D;

/** Where the first of these, in order, is that is `at` or later. */
function firstFrom(frames: readonly number[], at: number): number {
    let [low, high] = [0, frames.length];
    while (low < high) {
        const middle = (low + high) >> 1;
        if (frames[middle] < at) low = middle + 1;
        else high = middle;
    }
    return low;
}

function drawSpans(ctx: Ctx, { label, tracked, y }: TrackRow): void {
    ctx.fillStyle = `${colourOf(label, '#94a3b8')}55`;
    for (const { start, end } of tracked) {
        const [left, right] = [Math.max(GUTTER, xOf(start)), Math.min(scale.width, xOf(end))];
        if (right > left) ctx.fillRect(left, y + 4, Math.max(1, right - left), ROW - 8);
    }
}

/** Keyframes as diamonds. */
function drawKeyframes(ctx: Ctx, { label, keyframes, y }: TrackRow): void {
    ctx.fillStyle = colourOf(label, '#94a3b8');
    ctx.strokeStyle = theme.surface;
    ctx.lineWidth = 1;
    const middle = y + ROW / 2;
    const last = indexAt(scale.width);
    for (let place = firstFrom(keyframes, indexAt(GUTTER)); keyframes[place] <= last; place++) {
        const x = xOf(keyframes[place]) + frameWidth() / 2;
        if (x < GUTTER || x > scale.width) continue;
        ctx.beginPath();
        ctx.moveTo(x, middle - DIAMOND);
        ctx.lineTo(x + DIAMOND, middle);
        ctx.lineTo(x, middle + DIAMOND);
        ctx.lineTo(x - DIAMOND, middle);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
    }
}

/** The edge of a value, with the dot it is dragged by. */
function drawBoundary(ctx: Ctx, at: number, top: number, height: number): void {
    const x = Math.round(xOf(at)) + 0.5;
    if (x <= GUTTER || x >= scale.width) return;
    ctx.strokeStyle = theme.surface;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(x, top);
    ctx.lineTo(x, top + height);
    ctx.stroke();
    ctx.fillStyle = theme.ink2;
    ctx.beginPath();
    ctx.arc(x, top + height / 2, 3, 0, Math.PI * 2);
    ctx.fill();
}

function drawValue(ctx: Ctx, { start, end, value }: LaneSegment, colour: string, top: number, height: number): void {
    const [left, right] = [Math.max(GUTTER, xOf(start)), Math.min(scale.width, xOf(end))];
    if (right <= left) return;
    if (colour) {
        ctx.fillStyle = colour;
        ctx.fillRect(left, top, Math.max(1, right - left), height);
    }
    const text = attributeText(value);
    if (!text) return;
    ctx.save();
    ctx.beginPath();
    ctx.rect(left + 4, top, Math.max(0, right - left - 8), height);
    ctx.clip();
    ctx.fillStyle = colour ? inkOn(colour) : theme.ink3;
    ctx.font = `600 10px ${FONT}`;
    ctx.fillText(text, left + 6, top + height / 2);
    ctx.restore();
}

function drawLane(ctx: Ctx, lane: AttributeLane, label: string): void {
    const [top, height] = [lane.y + 2, lane.height - 4];
    ctx.fillStyle = theme.surface2;
    ctx.fillRect(GUTTER, top, Math.max(0, scale.width - GUTTER), height);
    movedLane(lane).forEach((segment, place) => {
        const ofTrack = segment.value === undefined ? '' : `${colourOf(label, '#64748b')}cc`;
        drawValue(ctx, segment, lane.scope === 'track' ? ofTrack : valueColour(lane.defn, segment.value), top, height);
        if (lane.scope === 'frame' && place > 0) drawBoundary(ctx, segment.start, top, height);
    });
}

export function drawRow(ctx: Ctx, row: TrackRow): void {
    ctx.save();
    ctx.beginPath();
    ctx.rect(GUTTER, row.y, scale.width - GUTTER, row.height);
    ctx.clip();
    drawSpans(ctx, row);
    drawKeyframes(ctx, row);
    for (const lane of row.lanes) drawLane(ctx, lane, row.label);
    ctx.restore();
}
