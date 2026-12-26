/** What moves on the canvas by itself: the light round a selected outline, and a class's pixels when it is picked. */
import { requestDraw, requestMoving } from '../state/redraw.js';
import { canvas } from '../state/view.js';

const reduced = matchMedia('(prefers-reduced-motion: reduce)');
reduced.addEventListener('change', requestDraw);

/** Whether the person asked for things to stand still. */
export const standsStill = (): boolean => reduced.matches;

/** How far the moving outlines have come. */
const moving = { dash: 0, neon: 0, phase: 0, at: 0 };
export const outline: Readonly<typeof moving> = moving;

/** Move the outlines on to `at`, the frame's time. */
export function moveOutlines(at: number): void {
    if (standsStill()) return;
    const delta = at - (moving.at || at);
    moving.dash = (moving.dash + delta * 0.05) % 40;
    moving.neon += delta * 0.18;
    moving.phase = (moving.phase + delta * 0.006) % (Math.PI * 2);
    moving.at = at;
}

/**
 * Something just drawn looks different a frame later: whatever moves says so
 * each time it is drawn, so nothing is drawn for what no longer shows.
 */
export function goesOn(): void {
    // Behind the grid of images nobody sees it; opening the editor draws it again.
    if (!standsStill() && getComputedStyle(canvas).visibility !== 'hidden') requestMoving();
}
