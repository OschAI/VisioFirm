/** The canvas fills its container, whatever folds or resizes around it. */
import { query, requireQuery } from '../core/dom.js';
import { resetView } from './drawing.js';
import { inView } from './state/image.js';
import { requestDraw } from './state/redraw.js';
import { fitTo, sizeView, viewport } from './state/view.js';

const container = requireQuery('.image-container');
const tools = query('.canvas-controls', container);

/**
 * Take the container's size; the image stays where it is on the canvas. The
 * canvas fills the container exactly: the image's header is a row above it.
 * False when there is nothing to take: it has that size, or is folded away.
 */
function takeSize(): boolean {
    const { clientWidth: width, clientHeight: height } = container;
    if (!width || !height || (width === viewport.width && height === viewport.height)) return false;
    // On a short canvas they take two columns.
    sizeView(width, height, tools?.offsetWidth ? width - tools.offsetLeft : 0);
    if (inView.picture) fitTo(inView.picture);
    return true;
}

/** For a picture just put in view: take the container's size, and show the whole of it. */
export function resizeCanvas(): void {
    takeSize();
    if (!inView.picture) return;
    fitTo(inView.picture);
    resetView();
}

const resizeListeners: Array<() => void> = [];

/** Told after the canvas took another size. */
export function onCanvasResize(listener: () => void): void {
    resizeListeners.push(listener);
}

/** Take the size the container has now, and show the whole image if `whole`. */
function follow(whole: boolean): void {
    if (!takeSize()) return;
    if (whole) resetView();
    for (const listener of resizeListeners) listener();
}

/** The panel beside the canvas, or under it, folds or opens: the whole image again, at once. */
export const followPanel = (): void => follow(true);

/** Draw again on a screen of another density: the window was moved there, or the page zoomed. */
function followDensity(): void {
    matchMedia(`(resolution: ${window.devicePixelRatio}dppx)`).addEventListener('change', () => {
        requestDraw();
        followDensity();
    }, { once: true });
}

/**
 * Follow the container, not just the window: the side panel and the strip of
 * images fold without a resize of the window ever firing. Another width shows
 * the whole image again. The classes below wrap onto another row and back as
 * edits are saved: that must not move the image under a person's hand.
 */
export function followCanvasContainer(): void {
    window.addEventListener('resize', () => follow(true));
    new ResizeObserver(() => follow(container.clientWidth !== viewport.width)).observe(container);
    followDensity();
}
