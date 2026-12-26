/**
 * When the canvas and the timeline are drawn: on the next frame after
 * something they show changed, both in the same one, and not at all while
 * nothing does. What changes the editor's state asks for it here (this
 * folder's modules), so that who calls them need not.
 */
import { onNextFrame } from '../../core/redraw.js';

interface Painters {
    canvas(): void;
    /** `onlyPlayhead`: nothing changed on the timeline but which frame is shown. */
    timeline(onlyPlayhead: boolean): void;
}

let painters: Painters | null = null;
const wanted = { canvas: false, timeline: false, playhead: false };

const next = onNextFrame(() => {
    const { canvas, timeline, playhead } = wanted;
    Object.assign(wanted, { canvas: false, timeline: false, playhead: false });
    if (canvas) painters?.canvas();
    if (timeline || playhead) painters?.timeline(!timeline);
});

function want(what: keyof typeof wanted): void {
    wanted[what] = true;
    next.ask();
}

/** Have the canvas drawn on the next frame. */
export const requestDraw = (): void => want('canvas');
/** Have the timeline drawn on the next frame, all of it. */
export const requestTimeline = (): void => want('timeline');
/** Have the timeline show which frame is in view now, and nothing else new. */
export const requestPlayhead = (): void => want('playhead');

/** What draws them. */
export function drawWith(how: Painters): void {
    painters = how;
    requestDraw();
    requestTimeline();
}
