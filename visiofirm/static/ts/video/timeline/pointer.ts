/** The pointer on the timeline: a click or a drag scrubs, with Shift it selects a range, and the edges of values move. */
import { pickItem } from '../items/store.js';
import { moveAttribute } from '../moveAttribute.js';
import { pause, seek } from '../player.js';
import { clip } from '../state/clip.js';
import { inView, onRead } from '../state/frames.js';
import { writable } from '../state/page.js';
import { requestTimeline } from '../state/redraw.js';
import { range, setRange } from '../state/range.js';
import { dropBoundary, holdBoundary, isHoldingBoundary, moveBoundary } from './boundary.js';
import { RULER, timelineLayout } from './layout.js';
import { markAt } from './marks.js';
import { scrollNames } from './names.js';
import { GUTTER, canvas, indexAt, scale, scrollTimeline, showAll, zoomTimeline } from './scale.js';

/** What a drag does: move an edge, scrub, or select from the frame it began on. */
type Drag = { kind: 'boundary' } | { kind: 'scrub' } | { kind: 'range'; from: number };
let drag: Drag | null = null;

function placeOf(event: MouseEvent): { x: number; y: number } {
    const { left, top } = canvas.getBoundingClientRect();
    return { x: event.clientX - left, y: event.clientY - top };
}

/** Where among the rows it is, which may be scrolled; above them all on the ruler. */
const rowsAt = (y: number): number => (y < RULER ? 0 : y + scale.top);

function scrubTo(index: number, moving: boolean): void {
    pause();
    seek(index, moving);
}

function press(event: PointerEvent): Drag | null {
    const { x, y } = placeOf(event);
    if (!clip.frames.length || event.button !== 0 || x < GUTTER) return null;
    const index = indexAt(x);
    if (event.shiftKey) {
        setRange({ start: index, end: index });
        return { kind: 'range', from: index };
    }
    const layout = timelineLayout();
    if (writable && holdBoundary(x, rowsAt(y), layout)) return { kind: 'boundary' };
    const mark = markAt(x, rowsAt(y), layout);
    if (mark) {
        pickItem(mark);
        return null;
    }
    scrubTo(index, false);
    return { kind: 'scrub' };
}

function handleMove(event: PointerEvent): void {
    if (!drag) return;
    const { x } = placeOf(event);
    const index = indexAt(x);
    if (drag.kind === 'boundary') moveBoundary(x);
    else if (drag.kind === 'range') setRange({ start: Math.min(drag.from, index), end: Math.max(drag.from, index) });
    else if (index !== inView.index) scrubTo(index, true);
}

function release(): void {
    const done = drag;
    drag = null;
    if (done?.kind === 'boundary') {
        const move = dropBoundary();
        if (move) void moveAttribute(move);
    } else if (done?.kind === 'range') {
        // A click without a drag clears the range rather than selecting one frame.
        if (range.selected?.start === range.selected?.end) setRange(null);
    } else if (done) {
        // A drag may have landed near the frame rather than on it: settle exactly.
        scrubTo(inView.index, false);
    }
}

export function initTimeline(): void {
    canvas.addEventListener('contextmenu', (event) => event.preventDefault());
    canvas.addEventListener('pointerdown', (event) => {
        release();
        drag = press(event);
        if (drag) canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener('pointermove', handleMove);
    canvas.addEventListener('pointerup', release);
    canvas.addEventListener('pointercancel', release);
    // What is held is of the annotations before: those of another video have other edges.
    onRead(() => {
        if (isHoldingBoundary()) dropBoundary();
        drag = null;
        requestTimeline();
    });
    canvas.addEventListener('wheel', (event) => {
        event.preventDefault();
        if (event.ctrlKey || event.metaKey) zoomTimeline(event.deltaY < 0 ? 1.2 : 1 / 1.2, placeOf(event).x);
        // Up and down through the rows where there are more than are seen, else through the video.
        else if (event.deltaX || event.shiftKey || !scrollNames(event.deltaY)) scrollTimeline(-(event.deltaX || event.deltaY));
    }, { passive: false });
    canvas.addEventListener('dblclick', showAll);
}
