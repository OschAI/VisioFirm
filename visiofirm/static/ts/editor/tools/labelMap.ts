/**
 * A Semantic Segmentation image's label map: one class index per pixel, 0 for
 * none, and the RLE masks the server stores it as.
 *
 * Pure arithmetic on typed arrays, no DOM, so the editor's tools are what the
 * server would compute: `visiofirm/services/semantic.py` encodes the same COCO
 * RLE (down the columns, unlabelled run first) and settles overlaps the same
 * way, the first mask to reach a pixel keeping it.
 */
import type { Mask } from '../../core/types.js';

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

/** All of a map. */
export const whole = ({ width, height }: { width: number; height: number }): Region => ({ x0: 0, y0: 0, x1: width, y1: height });

/**
 * Paint `value` wherever `mask` covers, `within` a region: over anything, or
 * with `onlyUnlabelled` where nothing is painted yet -- which is also how
 * masks are composed, the first to reach a pixel keeping it.
 */
export function paintMask(map: LabelMap, mask: Mask, value: number, onlyUnlabelled: boolean, within = whole(map)): Region | null {
    const [height, width] = mask.size;
    if (height !== map.height || width !== map.width) return null;
    const bounds = new Bounds();
    const last = within.x1 * height;
    let position = 0;
    for (let run = 0; run < mask.counts.length && position < last; run++) {
        const end = position + mask.counts[run];
        // Column-major: a run goes on at the top of the next column.
        for (let i = Math.max(position, within.x0 * height); run % 2 === 1 && i < Math.min(end, last);) {
            const x = Math.floor(i / height);
            const top = x * height;
            const bottom = Math.min(end - top, within.y1);
            for (let y = Math.max(i - top, within.y0); y < bottom; y++) {
                const at = y * width + x;
                if (onlyUnlabelled && map.data[at] !== 0) continue;
                map.data[at] = value;
                bounds.add(x, y);
            }
            i = top + height;
        }
        position = end;
    }
    return bounds.region();
}

/** Take everything off a region of the map. */
export function clearMap({ data, width }: LabelMap, { x0, y0, x1, y1 }: Region): void {
    for (let y = y0; y < y1; y++) data.fill(0, y * width + x0, y * width + x1);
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

/** The runs of one class while the map is read down its columns. */
class Runs {
    private readonly counts: number[] = [];
    private readonly bounds = new Bounds();
    private flipped = 0;

    constructor(private readonly value: number) {}

    /** The class starts, or stops, at pixel `at` of the columns laid end to end. */
    flip(at: number): void {
        this.counts.push(at - this.flipped);
        this.flipped = at;
    }

    add(x: number, y: number): void {
        this.bounds.add(x, y);
    }

    encoded(width: number, height: number): Encoded | null {
        const box = this.bounds.region();
        if (!box) return null;
        // The last run: labelled to the end if this class is the last pixel's.
        const counts = [...this.counts, width * height - this.flipped];
        return {
            value: this.value, mask: { size: [height, width], counts },
            x: box.x0, y: box.y0, width: box.x1 - box.x0, height: box.y1 - box.y0,
        };
    }
}

/**
 * The classes in `only` as RLE masks with their bounding boxes, in one pass
 * down the columns of `within`, which must hold all their pixels.
 */
export function encodeAll(map: LabelMap, only: ReadonlySet<number>, within: Region): Encoded[] {
    const { width, height, data } = map;
    const { x0, y0, x1, y1 } = within;
    const found = new Map<number, Runs>();
    const runsOf = (value: number): Runs => {
        const runs = found.get(value) ?? new Runs(value);
        found.set(value, runs);
        return runs;
    };
    // A run goes on in the next column only if every row is read.
    const joined = y0 === 0 && y1 === height;
    let previous = 0;
    /** The runs of the class being read; null between classes. */
    let current: Runs | null = null;
    for (let x = x0; x < x1; x++) {
        for (let y = y0; y < y1; y++) {
            const raw = data[y * width + x];
            const value = only.has(raw) ? raw : 0;
            if (value !== previous) {
                const i = x * height + y;
                current?.flip(i);
                current = value === 0 ? null : runsOf(value);
                current?.flip(i);
                previous = value;
            }
            current?.add(x, y);
        }
        const end = x * height + y1;
        // Nothing closes the run that ends with the last pixel: its count is the last.
        if (current && end < width * height && !(joined && x < x1 - 1)) {
            current.flip(end);
            current = null;
            previous = 0;
        }
    }
    return [...found.values()].map((runs) => runs.encoded(width, height))
        .filter((encoded): encoded is Encoded => encoded !== null).sort((a, b) => a.value - b.value);
}

/** The whole pixels of the map a region touches. */
export function clip(map: { width: number; height: number }, region: Region): Region {
    return {
        x0: Math.max(0, Math.floor(region.x0)), y0: Math.max(0, Math.floor(region.y0)),
        x1: Math.min(map.width, Math.ceil(region.x1)), y1: Math.min(map.height, Math.ceil(region.y1)),
    };
}

/** The values a region of the map holds. */
export function valuesIn(map: LabelMap, region: Region): Set<number> {
    const found = new Set<number>();
    for (let y = region.y0; y < region.y1; y++) {
        for (let x = region.x0; x < region.x1; x++) found.add(map.data[y * map.width + x]);
    }
    return found;
}

export const sameMask = (one: Mask, other: Mask): boolean => one === other
    || (one.counts.length === other.counts.length && one.counts.every((count, i) => count === other.counts[i]));

/** The rectangle a mask lies in. */
export const boxOf = ({ x, y, width, height }: { x: number; y: number; width: number; height: number }): Region =>
    ({ x0: x, y0: y, x1: x + width, y1: y + height });

/** Grow `region` to take in `other`; null is the empty region. */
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
    for (let seed = stack.pop(); seed !== undefined; seed = stack.pop()) {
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
 * `value` wherever `cover` is set: an RGBA image the size of `within`, such
 * as a filled polygon drawn on a canvas, read by its alpha.
 */
export function paintCover(map: LabelMap, cover: Uint8ClampedArray, within: Region, value: number,
                           onlyUnlabelled: boolean): Region | null {
    const bounds = new Bounds();
    let alpha = 3;
    for (let y = within.y0; y < within.y1; y++) {
        for (let x = within.x0; x < within.x1; x++, alpha += 4) {
            const at = y * map.width + x;
            if (cover[alpha] < 128 || (onlyUnlabelled && map.data[at] !== 0)) continue;
            map.data[at] = value;
            bounds.add(x, y);
        }
    }
    return bounds.region();
}
