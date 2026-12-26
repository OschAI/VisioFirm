/** A picture the size of the image, coloured pixel by pixel and drawn over it. */
import { viewport } from '../state/view.js';
import type { Region } from './labelMap.js';

/** Set the pixels `x0` to `x1` of row `y`, whose RGBA values begin at `out[from]`; all are 0 before. */
type ColourRow = (out: Uint8ClampedArray, from: number, y: number, x0: number, x1: number) => void;

/** The pixels coloured at once, at most: of an image of 100 megapixels only the canvas is held. */
const AT_ONCE = 1 << 20;

export class MaskLayer {
    private readonly canvas = document.createElement('canvas');

    /** Whether it holds the picture of an image of this size already; else it is blank now. */
    size(width: number, height: number): boolean {
        if (this.canvas.width === width && this.canvas.height === height) return true;
        this.canvas.width = width;
        this.canvas.height = height;
        return false;
    }

    /** Colour an area anew; the rest stays. */
    paint({ x0, y0, x1, y1 }: Region, colour: ColourRow): void {
        const context = this.canvas.getContext('2d');
        const width = x1 - x0;
        if (!context || width <= 0) return;
        const rows = Math.max(1, Math.floor(AT_ONCE / width));
        for (let top = y0; top < y1; top += rows) {
            const part = new ImageData(width, Math.min(rows, y1 - top));
            for (let row = 0; row < part.height; row++) colour(part.data, row * width * 4, top + row, x0, x1);
            context.putImageData(part, x0, top);
        }
    }

    draw(context: CanvasRenderingContext2D, width: number, height: number): void {
        context.drawImage(this.canvas, viewport.x, viewport.y, width, height);
    }
}
