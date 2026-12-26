/** The events and segments on the timeline: where each is, drawing them, and which one is under the pointer. */
import { inkOn } from '../../core/colour.js';
import type { TimestampedEvent } from '../../core/types.js';
import { itemsOf, pickedItem, segmentBegun, shownNumber, type ItemKind } from '../items/store.js';
import { nearestIndex } from '../state/clip.js';
import type { ItemRow, Layout } from './layout.js';
import { GUTTER, frameWidth, scale, xOf } from './scale.js';
import { FONT, markColour, theme } from './theme.js';

/** How close to an event's middle, and to a segment's ends, a click still picks it. */
const EVENT_REACH = 11;
const SEGMENT_REACH = 4;

type Ctx = CanvasRenderingContext2D;

const middleOf = ({ frame }: TimestampedEvent): number => xOf(nearestIndex(frame)) + frameWidth() / 2;

function spanOf({ frame, end_frame: end }: TimestampedEvent): { from: number; to: number } {
    const start = nearestIndex(frame);
    return { from: xOf(start), to: xOf(Math.max(start + 1, nearestIndex(end ?? frame + 1))) };
}

function drawEvent(ctx: Ctx, item: TimestampedEvent, number: number, { y, height }: ItemRow): void {
    const x = middleOf(item);
    if (x < GUTTER - 12 || x > scale.width + 12) return;
    const middle = y + height / 2;
    const picked = pickedItem()?.item === item;
    ctx.beginPath();
    ctx.arc(x, middle, picked ? 9 : 7, 0, Math.PI * 2);
    ctx.fillStyle = markColour(item.label);
    ctx.fill();
    ctx.strokeStyle = picked ? theme.accent : theme.surface;
    ctx.lineWidth = picked ? 2.5 : 1;
    ctx.stroke();
    ctx.fillStyle = '#fff';
    ctx.font = `700 9px ${FONT}`;
    ctx.textAlign = 'center';
    ctx.fillText(String(number), x, middle + 0.5);
    ctx.textAlign = 'left';
    ctx.save();
    ctx.beginPath();
    ctx.rect(x + 11, y, Math.max(0, scale.width - x - 12), height);
    ctx.clip();
    ctx.fillStyle = theme.ink2;
    ctx.font = `${picked ? 700 : 500} 10px ${FONT}`;
    ctx.fillText(item.label, x + 12, middle + 0.5);
    ctx.restore();
}

function drawSegment(ctx: Ctx, item: TimestampedEvent, number: number, { y, height }: ItemRow): void {
    const { from, to } = spanOf(item);
    const [left, right] = [Math.max(GUTTER, from), Math.min(scale.width, to)];
    if (right <= left) return;
    const colour = markColour(item.label);
    ctx.fillStyle = `${colour}cc`;
    ctx.beginPath();
    ctx.roundRect(left, y + 5, Math.max(2, right - left), height - 10, 4);
    ctx.fill();
    if (pickedItem()?.item === item) {
        ctx.strokeStyle = theme.accent;
        ctx.lineWidth = 2;
        ctx.stroke();
    }
    ctx.save();
    ctx.beginPath();
    ctx.rect(left + 3, y + 5, Math.max(0, right - left - 6), height - 10);
    ctx.clip();
    ctx.fillStyle = inkOn(colour);
    ctx.font = `600 10px ${FONT}`;
    ctx.fillText(`${item.label} · ${number}`, left + 5, y + height / 2);
    ctx.restore();
}

/** The segment whose key is held, from where it began to the frame shown. */
function drawBegun(ctx: Ctx, { y, height }: ItemRow, begun: number): void {
    const [first, last] = [begun, shownNumber()].map(nearestIndex).sort((a, b) => a - b);
    const from = xOf(first);
    const left = Math.max(GUTTER, from);
    const width = Math.min(scale.width, Math.max(xOf(last) + frameWidth(), from + 6)) - left;
    ctx.fillStyle = `${theme.accent}33`;
    ctx.fillRect(left, y + 5, width, height - 10);
    ctx.strokeStyle = theme.accent;
    ctx.lineWidth = 1;
    ctx.strokeRect(left + 0.5, y + 5.5, Math.max(1, width), height - 11);
}

const DRAW: Record<ItemKind, typeof drawEvent> = { event: drawEvent, segment: drawSegment };

export function drawMarks(ctx: Ctx, { itemRows }: Layout): void {
    for (const row of itemRows) {
        ctx.fillStyle = theme.surface2;
        ctx.fillRect(GUTTER, row.y + 1, Math.max(0, scale.width - GUTTER), row.height - 2);
        // Numbered in the order of the frames.
        itemsOf(row.kind).filter(({ task }) => task === row.task).sort((a, b) => a.frame - b.frame)
            .forEach((item, place) => DRAW[row.kind](ctx, item, place + 1, row));
    }
    const row = itemRows.find(({ kind }) => kind === 'segment');
    const begun = segmentBegun();
    if (row && begun !== null) drawBegun(ctx, row, begun);
}

/** The one with the least of what `measure` says, up to a limit; the later of two equal ones. */
function least(items: TimestampedEvent[], limit: number, measure: (item: TimestampedEvent) => number): TimestampedEvent | null {
    let found: TimestampedEvent | null = null;
    let best = limit;
    for (const item of items) {
        const size = measure(item);
        if (size > best) continue;
        best = size;
        found = item;
    }
    return found;
}

/** The event or segment at a place: the closest event, the shortest segment; null for none. */
export function markAt(x: number, y: number, { itemRows }: Layout): { kind: ItemKind; item: TimestampedEvent } | null {
    const row = itemRows.find((candidate) => y >= candidate.y && y <= candidate.y + candidate.height);
    if (!row) return null;
    const items = itemsOf(row.kind).filter(({ task }) => task === row.task);
    const item = row.kind === 'event'
        ? least(items, EVENT_REACH, (event) => Math.abs(x - middleOf(event)))
        : least(items, Number.MAX_VALUE, (segment) => {
            const { from, to } = spanOf(segment);
            return x >= from - SEGMENT_REACH && x <= to + SEGMENT_REACH ? to - from : Infinity;
        });
    return item && { kind: row.kind, item };
}
