/**
 * Where the activity tray stands. In an editor: over the canvas, beside its
 * tool rail. So it covers neither the bars above and below the canvas nor the
 * panel beside it, however these fold and wrap. The sizes go to the
 * style sheet (theme/feedback.css) as variables.
 */
const GAP = 12;
const NAMES = ['--vf-tray-right', '--vf-tray-bottom', '--vf-tray-room'];

export function keepTrayOver(canvas: HTMLElement, rail: HTMLElement): void {
    const place = (): void => {
        const { style } = document.body;
        const over = canvas.getBoundingClientRect();
        // The grid of images is shown.
        if (!over.width) {
            NAMES.forEach((name) => style.removeProperty(name));
            return;
        }
        const right = rail.offsetWidth ? rail.getBoundingClientRect().left : over.right;
        const sizes = [window.innerWidth - right + GAP, window.innerHeight - over.bottom + GAP, over.height - 2 * GAP];
        NAMES.forEach((name, i) => style.setProperty(name, `${sizes[i]}px`));
    };
    const sized = new ResizeObserver(place);
    [canvas, rail, document.documentElement].forEach((element) => sized.observe(element));
}

/** The height of the tray, which an open dialog leaves free under itself, so that no note lies over its buttons. */
export function tellHeight(tray: HTMLElement): void {
    new ResizeObserver(() => document.body.style.setProperty('--vf-tray-height', `${tray.offsetHeight}px`)).observe(tray);
}
