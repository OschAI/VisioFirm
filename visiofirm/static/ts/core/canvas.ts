/** A canvas's 2D context: there is no editor without one. */
export function contextOf(canvas: HTMLCanvasElement): CanvasRenderingContext2D {
    const context = canvas.getContext('2d');
    if (!context) throw new Error('This browser cannot draw on a canvas: the editor needs it');
    return context;
}
