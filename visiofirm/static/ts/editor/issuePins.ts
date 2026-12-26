import { requestDraw } from './state/redraw.js';
import { canvas, toCanvasCoords, toImageCoords } from './state/view.js';
import { h, setPicked } from '../core/dom.js';
import type { IssueCategory, Point } from '../core/types.js';

/**
 * Comments and issues pinned to a point of the image, drawn over it as
 * numbered dots, and the one-click "pin here" that places a new one.
 */

export const ISSUE_LABEL: Record<IssueCategory, string> = {
    wrong_class: 'Wrong class',
    missing_object: 'Missing object',
    extra_object: 'Extra object',
    inaccurate_shape: 'Inaccurate shape',
    other: 'Other',
};

const ISSUE_CATEGORIES: readonly IssueCategory[] = ['wrong_class', 'missing_object', 'extra_object', 'inaccurate_shape', 'other'];

/** The categories as buttons in ``container``; returns what marks the one chosen. */
export function categoryPicker(
    container: HTMLElement, onPick: (category: IssueCategory) => void,
): (chosen: IssueCategory | null) => void {
    const buttons = ISSUE_CATEGORIES.map((category) => h('button', {
        type: 'button', 'data-category': category, onclick: () => onPick(category),
    }, ISSUE_LABEL[category]));
    container.replaceChildren(...buttons);
    return (chosen) => buttons.forEach((button) => setPicked(button, button.dataset.category === chosen));
}

interface Pin extends Point {
    number: number;
    issue: boolean;
}

const RADIUS = 9;
let pins: Pin[] = [];

export function setPins(next: Pin[]): void {
    if (!pins.length && !next.length) return;
    pins = next;
    requestDraw();
}

/** Draw the open pins; called at the end of every redraw of the image. */
export function drawPins(ctx: CanvasRenderingContext2D): void {
    ctx.save();
    ctx.font = 'bold 11px system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    for (const pin of pins) {
        const at = toCanvasCoords(pin.x, pin.y);
        ctx.beginPath();
        ctx.arc(at.x, at.y, RADIUS, 0, Math.PI * 2);
        ctx.fillStyle = pin.issue ? '#b91c1c' : '#1d4ed8';
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = '#ffffff';
        ctx.stroke();
        ctx.fillStyle = '#ffffff';
        ctx.fillText(String(pin.number), at.x, at.y);
    }
    ctx.restore();
}

/**
 * The next click on the image says where a comment goes, and does nothing
 * else: it is caught before the drawing tools see it. Escape cancels.
 */
export function pickPoint(): Promise<Point | null> {
    const target = canvas;
    if (!target) return Promise.resolve(null);
    target.classList.add('is-pinning');
    return new Promise((resolve) => {
        const finish = (point: Point | null) => {
            target.classList.remove('is-pinning');
            target.removeEventListener('pointerdown', onPointer, true);
            document.removeEventListener('keydown', onKey, true);
            resolve(point);
        };
        const onPointer = (event: PointerEvent) => {
            event.stopImmediatePropagation();
            event.preventDefault();
            const box = target.getBoundingClientRect();
            const point = toImageCoords(event.clientX - box.left, event.clientY - box.top);
            finish({ x: Math.round(point.x), y: Math.round(point.y) });
        };
        const onKey = (event: KeyboardEvent) => {
            if (event.key !== 'Escape') return;
            event.stopImmediatePropagation();
            finish(null);
        };
        target.addEventListener('pointerdown', onPointer, true);
        document.addEventListener('keydown', onKey, true);
    });
}
