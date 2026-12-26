/**
 * Drawing when something changed: on the next frame, once however often it is
 * asked for, and not at all while nobody asks. In a background tab the next
 * frame is when the tab comes back.
 */
export interface NextFrame {
    ask(): void;
    /** Not after all: nothing is drawn until it is asked for again. */
    drop(): void;
}

/** `draw` is given the frame's time. Asking while it draws is for the frame after. */
export function onNextFrame(draw: (at: number) => void): NextFrame {
    let pending = 0;
    return {
        ask: () => {
            pending ||= requestAnimationFrame((at) => {
                pending = 0;
                draw(at);
            });
        },
        drop: () => {
            cancelAnimationFrame(pending);
            pending = 0;
        },
    };
}
