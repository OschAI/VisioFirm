/**
 * The label maps of two people made one, pixel by pixel: each is of who
 * changed it since the page last read or saved the map. A suggestion that was
 * accepted paints its pixels, one rejected or changed gives them up. A pixel
 * has no room for two: one that both changed shows theirs, or mine where they
 * only took paint away, and is asked about.
 */
import { isMask, type MaskShape } from '../../core/annotypes/shapes.js';
import type { Annotation } from '../../core/types.js';
import { isSame } from '../shared/matching.js';
import { mergeObjects, type Merged } from '../shared/merging.js';
import { blankMap, encodeAll, paintMask, whole, type LabelMap } from './labelMap.js';

const isPainted = (a: Annotation): a is MaskShape => isMask(a) && !a.isPreannotation;

/** The masks people painted for one task, as one map; `labels` takes in the classes it meets. */
function mapOf(annotations: readonly Annotation[], [height, width]: [number, number], labels: string[]): LabelMap {
    const map = blankMap(width, height);
    for (const { mask, label } of annotations.filter(isPainted)) {
        if (!labels.includes(label)) labels.push(label);
        paintMask(map, mask, labels.indexOf(label) + 1, true);
    }
    return map;
}

/** The masks of a map; one that `like` has already stays the same object. */
function masksOf(map: LabelMap, labels: readonly string[], task: string | undefined, like: readonly Annotation[]): Annotation[] {
    return encodeAll(map, new Set(labels.map((_, index) => index + 1)), whole(map)).map(({ value, ...encoded }) => {
        const label = labels[value - 1];
        const { attributes } = like.find((a) => a.label === label) ?? {};
        return { type: 'mask', label, rotation: 0, isPreannotation: false, ...encoded, ...(task ? { task } : {}), ...(attributes ? { attributes } : {}) };
    });
}

function mergeMasks(mine: readonly Annotation[], base: readonly Annotation[], theirs: readonly Annotation[]): Merged {
    const any = [...mine, ...theirs].find(isPainted);
    if (!any) return { annotations: [], taken: 0, gone: 0, asked: [], onlyTheirs: false, unclear: false, keep: (_, now) => [...now] };
    const { mask: { size }, task } = any;
    const labels: string[] = [];
    const [own, was, other] = [mine, base, theirs].map((masks) => mapOf(masks, size, labels));
    /** What was suggested and is so no more, by what one of the two did. */
    const [givenUp, givenUpThere] = [mine, theirs].map((now) => mapOf(
        base.filter((a) => a.isPreannotation && !now.some((other) => isSame(a, other))).map((a) => ({ ...a, isPreannotation: false })), size, labels));
    const merged = blankMap(own.width, own.height);
    /** Where both changed it, each otherwise. */
    const differs = new Uint8Array(own.data.length);
    const asked = new Set<number>();
    let taken = 0;
    for (let at = 0; at < merged.data.length; at++) {
        const [mineAt, there, before] = [own.data[at], other.data[at], was.data[at]];
        if (mineAt === there) {
            merged.data[at] = there;
            continue;
        }
        const changedHere = mineAt !== before || (there !== 0 && givenUp.data[at] === there);
        const changedThere = there !== before || (mineAt !== 0 && givenUpThere.data[at] === mineAt);
        merged.data[at] = changedThere && (!changedHere || there) ? there : mineAt;
        if (merged.data[at] === there) taken++;
        if (!changedHere || !changedThere) continue;
        differs[at] = 1;
        for (const value of [mineAt, there]) if (value) asked.add(value);
    }
    return {
        annotations: masksOf(merged, labels, task, [...mine, ...theirs]),
        taken,
        gone: [...new Set(own.data)].filter((value) => !merged.data.includes(value)).length,
        asked: [...asked].map((value) => labels[value - 1]),
        onlyTheirs: asked.size > 0,
        unclear: false,
        keep: (side, now) => {
            const [map, wanted] = [mapOf(now, size, labels), side === 'mine' ? own : other];
            for (let at = 0; at < map.data.length; at++) {
                // Not where it was painted since.
                if (differs[at] && map.data[at] === merged.data[at]) map.data[at] = wanted.data[at];
            }
            return masksOf(map, labels, task, now);
        },
    };
}

/** Everything on an image: label maps pixel by pixel, whatever else object by object. */
export function mergeImage(
    mine: readonly Annotation[], base: readonly Annotation[], theirs: readonly Annotation[], oneOnly: (annotation: Annotation) => boolean,
): Merged {
    const unpainted = (all: readonly Annotation[]): Annotation[] => all.filter((a) => !isPainted(a));
    const tasks = new Set([...mine, ...theirs].filter(isPainted).map(({ task }) => task));
    const maps = [...tasks].map((task) => {
        const [own, was, other] = [mine, base, theirs].map((all) => all.filter((a) => isMask(a) && a.task === task));
        return { task, merged: mergeMasks(own, was, other) };
    });
    const objects = mergeObjects(unpainted(mine), unpainted(base), unpainted(theirs), oneOnly);
    const all = [...maps.map(({ merged }) => merged), objects];
    return {
        annotations: all.flatMap(({ annotations }) => annotations),
        taken: all.reduce((sum, { taken }) => sum + taken, 0),
        gone: all.reduce((sum, { gone }) => sum + gone, 0),
        asked: all.flatMap(({ asked }) => asked),
        onlyTheirs: all.some((one) => one.onlyTheirs),
        unclear: all.some((one) => one.unclear),
        keep: (side, now) => [
            ...maps.flatMap(({ task, merged }) => merged.keep(side, now.filter((a) => isPainted(a) && a.task === task))),
            ...objects.keep(side, unpainted(now)),
        ],
    };
}
