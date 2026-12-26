import { dialogIsOpen, isTypingTarget } from '../../core/dom.js';

/**
 * Hold Shift, or Space where `withSpace` says so, over a canvas and the cursor becomes a hand; drag and the view
 * follows until the button is released, key or not: `moveTo` says where the
 * image's corner goes. The press is the
 * canvas's own, so no tool sees it: a Shift-click never draws, segments or
 * grabs a handle.
 */
interface Pannable {
    x: number;
    y: number;
}

/** Space is down, and what a tap of it does: nothing once the view was dragged with it. */
let space: { tap: (() => void) | null } | null = null;

/** Do what a key does; with Space, once it is let go of and nothing was dragged meanwhile. */
export function onTap(run: () => void): void {
    if (space) space.tap = run;
    else run();
}

export function enablePan(
    canvas: HTMLCanvasElement, view: Readonly<Pannable>, moveTo: (x: number, y: number) => void, withSpace = false,
): void {
    let hovering = false;
    let drag: { x: number; y: number } | null = null;

    const showHand = (shift: boolean): void => {
        canvas.classList.toggle('vf-pan-ready', (shift || space !== null) && hovering && !drag);
        canvas.classList.toggle('vf-panning', drag !== null);
    };

    canvas.addEventListener('mouseenter', (e) => { hovering = true; showHand(e.shiftKey); });
    canvas.addEventListener('mouseleave', (e) => { hovering = false; showHand(e.shiftKey); });
    window.addEventListener('keydown', (e) => { if (e.key === 'Shift') showHand(true); });
    window.addEventListener('keyup', (e) => { if (e.key === 'Shift') showHand(false); });

    if (withSpace) {
        // Capture, so that it is known before the key does what it is set to.
        window.addEventListener('keydown', (e) => {
            if (e.code !== 'Space' || e.repeat || e.ctrlKey || e.metaKey || e.altKey || isTypingTarget(e.target) || dialogIsOpen()) return;
            space = { tap: null };
            showHand(e.shiftKey);
        }, true);
        const letGo = (tapped: boolean): void => {
            const tap = tapped ? space?.tap : null;
            space = null;
            showHand(false);
            tap?.();
        };
        window.addEventListener('keyup', (e) => { if (e.code === 'Space') letGo(true); });
        window.addEventListener('blur', () => letGo(false));
    }

    // Capture, so this runs before the editor's own mousedown on the canvas.
    canvas.addEventListener('mousedown', (e) => {
        if (!(e.shiftKey || space) || e.button !== 0) return;
        if (space) space.tap = null;
        e.stopImmediatePropagation();
        e.preventDefault();
        drag = { x: e.clientX - view.x, y: e.clientY - view.y };
        showHand(true);
    }, { capture: true });
    window.addEventListener('mousemove', (e) => {
        if (!drag) return;
        moveTo(e.clientX - drag.x, e.clientY - drag.y);
    });
    window.addEventListener('mouseup', (e) => {
        if (!drag) return;
        drag = null;
        showHand(e.shiftKey);
    });
}
