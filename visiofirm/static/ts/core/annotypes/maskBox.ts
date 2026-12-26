/** The rectangle a mask's pixels lie in. */
import type { Mask } from '../types.js';

/** In image pixels, read off its runs down the columns; null for a mask of no pixels. */
export function maskBox({ size: [rows], counts }: Mask): { x: number; y: number; width: number; height: number } | null {
    let [left, top, right, bottom] = [Infinity, Infinity, -Infinity, -Infinity];
    let from = 0;
    counts.forEach((count, run) => {
        const last = from + count - 1;
        if (run % 2 === 1 && count) {
            const [first, end] = [Math.floor(from / rows), Math.floor(last / rows)];
            // A run into the next column goes over the bottom, and on from the top.
            const over = end > first;
            left = Math.min(left, first);
            right = Math.max(right, end + 1);
            top = Math.min(top, over ? 0 : from % rows);
            bottom = Math.max(bottom, over ? rows : last % rows + 1);
        }
        from += count;
    });
    return right > left ? { x: left, y: top, width: right - left, height: bottom - top } : null;
}
