/**
 * When the canvas is drawn: on the next frame after something it shows
 * changed, once however much did, and not at all while nothing does.
 *
 * What changes the editor's state asks for it here (this folder's modules, the
 * brush's settings, the pins), so that who calls them need not.
 */
import { onNextFrame } from '../../core/redraw.js';

/** `at` is the frame's time; `holds` when only what moves was asked for since the last drawing. */
type Draw = (at: number, holds: boolean) => void;

let draw: Draw | null = null;
const followers: Array<(holds: boolean) => void> = [];
let holds = true;
const next = onNextFrame((at) => {
    const held = holds;
    holds = true;
    draw?.(at, held);
    for (const follow of followers) follow(held);
});

/** What draws the canvas. */
export function drawWith(how: Draw): void {
    draw = how;
    requestDraw();
}

/** Told with every drawing, and whether only what moves was asked for: for what stands beside the canvas and depends on all that it shows. */
export function onRedraw(follow: (holds: boolean) => void): void {
    followers.push(follow);
}

/** Have the canvas drawn on the next frame. */
export function requestDraw(): void {
    holds = false;
    requestMoving();
}

/**
 * The same, when nothing may look different but what is selected, being drawn
 * or under the pointer, and the place in the view: the rest is then not drawn
 * again (draw/sheets.ts). Whoever is not sure of that calls `requestDraw`.
 */
export function requestMoving(): void {
    next.ask();
}
