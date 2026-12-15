/**
 * Hold Shift over a canvas and the cursor becomes a hand; drag and the view
 * follows until the button is released, Shift or not. The press is the
 * canvas's own, so no tool sees it: a Shift-click never draws, segments or
 * grabs a handle.
 */
interface Pannable {
    x: number;
    y: number;
}

export function enableShiftPan(canvas: HTMLCanvasElement, view: Pannable, moved: () => void): void {
    let hovering = false;
    let drag: { x: number; y: number } | null = null;

    const showHand = (shift: boolean): void => {
        canvas.classList.toggle('vf-pan-ready', shift && hovering && !drag);
        canvas.classList.toggle('vf-panning', drag !== null);
    };

    canvas.addEventListener('mouseenter', (e) => { hovering = true; showHand(e.shiftKey); });
    canvas.addEventListener('mouseleave', (e) => { hovering = false; showHand(e.shiftKey); });
    window.addEventListener('keydown', (e) => { if (e.key === 'Shift') showHand(true); });
    window.addEventListener('keyup', (e) => { if (e.key === 'Shift') showHand(false); });

    // Capture, so this runs before the editor's own mousedown on the canvas.
    canvas.addEventListener('mousedown', (e) => {
        if (!e.shiftKey || e.button !== 0) return;
        e.stopImmediatePropagation();
        e.preventDefault();
        drag = { x: e.clientX - view.x, y: e.clientY - view.y };
        showHand(true);
    }, { capture: true });
    window.addEventListener('mousemove', (e) => {
        if (!drag) return;
        view.x = e.clientX - drag.x;
        view.y = e.clientY - drag.y;
        moved();
    });
    window.addEventListener('mouseup', (e) => {
        if (!drag) return;
        drag = null;
        showHand(e.shiftKey);
    });
}
