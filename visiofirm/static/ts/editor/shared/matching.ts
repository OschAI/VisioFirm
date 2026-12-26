/**
 * Which object of one state of an item is which of another. The page knows
 * its own by their shape, through edits, undo and saves. The server keeps no
 * names: what somebody else did is told by the track and by what is stored,
 * and a changed one is only taken for the one before where no other can be meant.
 */
import { shapeOf, succeed } from '../../core/annotypes/identity.js';
import { contentOf, toServer } from '../../core/api/wire.js';
import type { Annotation } from '../../core/types.js';

/** Below this, two numbers are one written twice. */
const OFF = 0.001;

/** The same values; what is null is not there. */
function near(a: unknown, b: unknown): boolean {
    if (typeof a === 'number' && typeof b === 'number') return Math.abs(a - b) <= OFF;
    if (typeof a !== 'object' || typeof b !== 'object' || !a || !b) return (a ?? null) === (b ?? null);
    const [one, other] = [new Map(Object.entries(a)), new Map(Object.entries(b))];
    return [...new Set([...one.keys(), ...other.keys()])].every((key) => near(one.get(key), other.get(key)));
}

/** The same object in the same state, whatever its track. */
export function isSame(a: Annotation, b: Annotation): boolean {
    if (a.label !== b.label || !a.isPreannotation !== !b.isPreannotation) return false;
    if (a.x !== undefined && b.x !== undefined && Math.abs(a.x - b.x) > OFF) return false;
    const [one, other] = [a, b].map((each) => ({ ...toServer(each), track_id: null }));
    return near(one, other);
}

/** The ones of `now` that surely are one of `before`: by the shape, the track, or all that is stored but the track. */
export function match(before: readonly Annotation[], now: readonly Annotation[]): Map<Annotation, Annotation> {
    const found = new Map<Annotation, Annotation>();
    const left = new Set(now);
    const by = (name: (annotation: Annotation) => unknown): void => {
        const named = new Map<unknown, Annotation[]>();
        for (const other of left) named.set(name(other), [...named.get(name(other)) ?? [], other]);
        for (const one of before) {
            const other = found.has(one) || name(one) == null ? undefined : named.get(name(one))?.pop();
            if (!other) continue;
            found.set(one, other);
            left.delete(other);
        }
    };
    by(shapeOf);
    by(({ track_id }) => track_id);
    by(({ track_id: _track, ...stored }) => `${!stored.isPreannotation} ${contentOf([stored])}`);
    return found;
}

/** `now` was read from the server: what the page had of it already, `before`, goes on as the same shapes. */
export function recognise(before: readonly Annotation[], now: readonly Annotation[]): void {
    for (const [one, other] of match(before, now)) succeed(one, other);
}

type Sides = [number, number, number, number];

/** The upright rectangle around an object; none for one without a place. */
function sides({ x, y, width, height, points, keypoints, box3d }: Annotation): Sides | null {
    const corners: Array<[number, number]> = box3d
        ? [[box3d.cx - box3d.length / 2, box3d.cy - box3d.width / 2], [box3d.cx + box3d.length / 2, box3d.cy + box3d.width / 2]]
        : keypoints ? keypoints.filter(([, , v]) => v > 0).map(([px, py]) => [px, py])
        : points?.length ? points.map((point) => [point.x, point.y])
        : x !== undefined && y !== undefined ? [[x, y], [x + (width ?? 0), y + (height ?? 0)]] : [];
    if (!corners.length) return null;
    const [across, down] = [corners.map(([px]) => px), corners.map(([, py]) => py)];
    return [Math.min(...across), Math.min(...down), Math.max(...across), Math.max(...down)];
}

const isPlace = (a: Sides | null, b: Sides | null): boolean => a === b || Boolean(a && b && a.every((side, i) => Math.abs(side - b[i]) <= OFF));

/** Whether one of these may have been made of the other: they overlap, or it was moved as it is. */
function mayBe(a: Annotation, one: Sides | null, b: Annotation, other: Sides | null): boolean {
    if (a.type !== b.type || a.task !== b.task) return false;
    if (!one || !other) return one === other;
    const overlaps = one[0] < other[2] && other[0] < one[2] && one[1] < other[3] && other[1] < one[3];
    const wider = one[2] - one[0] - (other[2] - other[0]);
    const higher = one[3] - one[1] - (other[3] - other[1]);
    return overlaps || (a.label === b.label && Math.abs(wider) <= OFF && Math.abs(higher) <= OFF) || isPlace(one, other);
}

/** What somebody else may have made of these: `pairs` where it is clear, else all that it may be. */
export function guess(before: readonly Annotation[], now: readonly Annotation[]): { pairs: Map<Annotation, Annotation>; unclear: Map<Annotation, Annotation[]> } {
    const places = new Map([...before, ...now].map((each) => [each, sides(each)]));
    const placeOf = (each: Annotation): Sides | null => places.get(each) ?? null;
    const may = new Map(before.map((one) => [one, now.filter((other) => mayBe(one, placeOf(one), other, placeOf(other)))]));
    const from = new Map(now.map((other) => [other, [] as Annotation[]]));
    for (const [one, others] of may) for (const other of others) from.get(other)?.push(one);
    /** The only one in the same place, as with another class. */
    const inPlace = new Map<Annotation, Annotation>();
    for (const [one, others] of may) {
        const [other, ...more] = others.filter((each) => isPlace(placeOf(one), placeOf(each)));
        if (other && !more.length && from.get(other)?.filter((each) => isPlace(placeOf(each), placeOf(other))).length === 1) inPlace.set(one, other);
    }
    const [pairs, unclear] = [new Map<Annotation, Annotation>(), new Map<Annotation, Annotation[]>()];
    for (const [one, others] of may) {
        const other = inPlace.get(one) ?? others[0];
        if (!other) continue;
        const isClear = (inPlace.has(one) || others.length === 1) && from.get(other)?.every((each) => each === one || (inPlace.has(one) && inPlace.has(each)));
        if (isClear) pairs.set(one, other);
        else unclear.set(one, others);
    }
    return { pairs, unclear };
}
