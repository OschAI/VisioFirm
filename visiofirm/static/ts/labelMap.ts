/**
 * A Semantic Segmentation image's label map: one class index per pixel, 0 for
 * none, and the RLE masks the server stores it as.
 *
 * Pure arithmetic on typed arrays, no DOM, so the editor's tools are what the
 * server would compute: `visiofirm/services/semantic.py` encodes the same COCO
 * RLE (down the columns, unlabelled run first) and settles overlaps the same
 * way, the first mask to reach a pixel keeping it.
 */
import type { Mask } from './types.js';

export interface LabelMap {
    width: number;
    height: number;
    /** Row-major; index `i + 1` is the editor's `labels[i]`. */
    data: Uint16Array;
}

/** A rectangle of pixels, inclusive of `x0, y0` and exclusive of `x1, y1`. */
export interface Region {
    x0: number;
    y0: number;
    x1: number;
    y1: number;
}

export function blankMap(width: number, height: number): LabelMap {
    return { width, height, data: new Uint16Array(width * height) };
}

/** Track the bounds of the pixels a tool changed. */
class Bounds {
    private x0 = Infinity;
    private y0 = Infinity;
    private x1 = -Infinity;
    private y1 = -Infinity;

    add(x: number, y: number): void {
        if (x < this.x0) this.x0 = x;
        if (x >= this.x1) this.x1 = x + 1;
        if (y < this.y0) this.y0 = y;
        if (y >= this.y1) this.y1 = y + 1;
    }

    region(): Region | null {
        return this.x1 > this.x0 ? { x0: this.x0, y0: this.y0, x1: this.x1, y1: this.y1 } : null;
    }
}

/**
 * Paint `value` wherever `mask` covers: over anything, or with
 * `onlyUnlabelled` where nothing is painted yet -- which is also how masks
 * are composed, the first to reach a pixel keeping it.
 */
export function paintMask(map: LabelMap, mask: Mask, value: number, onlyUnlabelled: boolean): Region | null {
    const [height, width] = mask.size;
    if (height !== map.height || width !== map.width) return null;
    const bounds = new Bounds();
    let position = 0;
    for (let run = 0; run < mask.counts.length; run++) {
        const end = position + mask.counts[run];
        if (run % 2 === 1) {
            for (let i = position; i < end; i++) {
                // Column-major i: column i / height, row i % height.
                const x = Math.floor(i / height);
                const y = i % height;
                const at = y * width + x;
                if (onlyUnlabelled && map.data[at] !== 0) continue;
                map.data[at] = value;
                bounds.add(x, y);
            }
        }
        position = end;
    }
    return bounds.region();
}

/** One class's pixels in a label map, and their bounds. */
export interface Encoded {
    value: number;
    mask: Mask;
    x: number;
    y: number;
    width: number;
    height: number;
}

/**
 * The classes in `only` (every class when null) as RLE masks with their bounding
 * boxes, in one pass over columns `from` to `to`, which must hold all their pixels.
 */
export function encodeAll(map: LabelMap, only: ReadonlySet<number> | null = null,
                          from = 0, to = map.width): Encoded[] {
    const { width, height, data } = map;
    const runs = new Map<number, number[]>();
    const lastFlip = new Map<number, number>();
    const bounds = new Map<number, Region>();
    let previous = 0;
    let i = from * height;
    for (let x = from; x < to; x++) {
        for (let y = 0; y < height; y++, i++) {
            const raw = data[y * width + x];
            const value = only === null || only.has(raw) ? raw : 0;
            if (value !== previous) {
                if (previous !== 0) {
                    runs.get(previous).push(i - lastFlip.get(previous));
                    lastFlip.set(previous, i);
                }
                if (value !== 0) {
                    if (!runs.has(value)) {
                        runs.set(value, []);
                        lastFlip.set(value, 0);
                    }
                    runs.get(value).push(i - lastFlip.get(value));
                    lastFlip.set(value, i);
                }
                previous = value;
            }
            if (value !== 0) {
                const box = bounds.get(value);
                if (box) {
                    box.x0 = Math.min(box.x0, x);
                    box.x1 = Math.max(box.x1, x + 1);
                    box.y0 = Math.min(box.y0, y);
                    box.y1 = Math.max(box.y1, y + 1);
                } else {
                    bounds.set(value, { x0: x, y0: y, x1: x + 1, y1: y + 1 });
                }
            }
        }
    }
    // Stopped short of the last column: a run still open ends here.
    if (previous !== 0 && i < width * height) {
        runs.get(previous).push(i - lastFlip.get(previous));
        lastFlip.set(previous, i);
    }
    return [...runs.entries()].sort(([a], [b]) => a - b).map(([value, counts]) => {
        // The last run: labelled to the end if this class is the last pixel's.
        counts.push(width * height - lastFlip.get(value));
        const box = bounds.get(value);
        return {
            value,
            mask: { size: [height, width], counts },
            x: box.x0, y: box.y0, width: box.x1 - box.x0, height: box.y1 - box.y0,
        };
    });
}

function clip(map: LabelMap, region: Region): Region {
    return {
        x0: Math.max(0, Math.floor(region.x0)), y0: Math.max(0, Math.floor(region.y0)),
        x1: Math.min(map.width, Math.ceil(region.x1)), y1: Math.min(map.height, Math.ceil(region.y1)),
    };
}

/** Grow `region` to take in `other`; null is the empty region. */
/** The values a region of the map holds. */
export function valuesIn(map: LabelMap, region: Region): Set<number> {
    const found = new Set<number>();
    for (let y = region.y0; y < region.y1; y++) {
        for (let x = region.x0; x < region.x1; x++) found.add(map.data[y * map.width + x]);
    }
    return found;
}

export function union(region: Region | null, other: Region): Region {
    if (!region) return { ...other };
    return {
        x0: Math.min(region.x0, other.x0), y0: Math.min(region.y0, other.y0),
        x1: Math.max(region.x1, other.x1), y1: Math.max(region.y1, other.y1),
    };
}

/**
 * A round brush dragged from `from` to `to` (image pixels): `value` on every
 * pixel within `radius` of the segment, or, given `over`, only on the pixels
 * that hold it -- 0 for unlabelled ones, a class to erase only that class.
 */
export function brushLine(map: LabelMap, from: { x: number; y: number }, to: { x: number; y: number },
                          radius: number, value: number, over: number | null): Region {
    const region = clip(map, {
        x0: Math.min(from.x, to.x) - radius, y0: Math.min(from.y, to.y) - radius,
        x1: Math.max(from.x, to.x) + radius + 1, y1: Math.max(from.y, to.y) + radius + 1,
    });
    const dx = to.x - from.x;
    const dy = to.y - from.y;
    const length = dx * dx + dy * dy;
    const reach = radius * radius;
    for (let y = region.y0; y < region.y1; y++) {
        for (let x = region.x0; x < region.x1; x++) {
            // The pixel's centre against the nearest point of the segment.
            const px = x + 0.5 - from.x;
            const py = y + 0.5 - from.y;
            const t = length > 0 ? Math.max(0, Math.min(1, (px * dx + py * dy) / length)) : 0;
            const ex = px - t * dx;
            const ey = py - t * dy;
            if (ex * ex + ey * ey > reach) continue;
            const at = y * map.width + x;
            if (over === null || map.data[at] === over) map.data[at] = value;
        }
    }
    return region;
}

/**
 * Flood the 4-connected area of the clicked pixel's class with `value`.
 * With `onlyUnlabelled`, only an unlabelled area is filled.
 */
export function floodFill(map: LabelMap, x: number, y: number, value: number,
                          onlyUnlabelled: boolean): Region | null {
    const { width, height, data } = map;
    const sx = Math.floor(x);
    const sy = Math.floor(y);
    if (sx < 0 || sy < 0 || sx >= width || sy >= height) return null;
    const target = data[sy * width + sx];
    if (target === value || (onlyUnlabelled && target !== 0)) return null;
    let region: Region | null = null;
    const stack = [sy * width + sx];
    while (stack.length) {
        const seed = stack.pop();
        if (data[seed] !== target) continue;
        const row = Math.floor(seed / width);
        let left = seed % width;
        let right = left;
        while (left > 0 && data[row * width + left - 1] === target) left--;
        while (right < width - 1 && data[row * width + right + 1] === target) right++;
        for (let cx = left; cx <= right; cx++) {
            data[row * width + cx] = value;
            if (row > 0 && data[(row - 1) * width + cx] === target) stack.push((row - 1) * width + cx);
            if (row < height - 1 && data[(row + 1) * width + cx] === target) stack.push((row + 1) * width + cx);
        }
        region = union(region, { x0: left, y0: row, x1: right + 1, y1: row + 1 });
    }
    return region;
}

/**
 * `value` wherever `cover` is set: an RGBA image the size of the map, such
 * as a filled polygon drawn on a canvas, read by its alpha.
 */
export function paintCover(map: LabelMap, cover: Uint8ClampedArray, value: number,
                           onlyUnlabelled: boolean): Region | null {
    const bounds = new Bounds();
    for (let at = 0; at < map.data.length; at++) {
        if (cover[at * 4 + 3] < 128 || (onlyUnlabelled && map.data[at] !== 0)) continue;
        map.data[at] = value;
        bounds.add(at % map.width, Math.floor(at / map.width));
    }
    return bounds.region();
}
