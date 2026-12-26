/**
 * Two people changed the same item: their save and what the page has, made
 * one by what each did since the page last read or saved it. What one of them
 * left alone is as the other has it, whatever that is; what both changed,
 * each otherwise, is asked about, and nothing of either is thrown away before
 * the answer. For images and the frames of videos alike.
 */
import { shapeOf, succeed } from '../../core/annotypes/identity.js';
import { contentOf } from '../../core/api/wire.js';
import type { Annotation } from '../../core/types.js';
import { guess, isSame, match } from './matching.js';

export type Side = 'mine' | 'theirs';

export interface Merged {
    annotations: Annotation[];
    /** How many of theirs were not here, or not as they have them. */
    taken: number;
    /** How many were left alone here and are gone, as they deleted them. */
    gone: number;
    /** The classes of what both decided on, each otherwise. */
    asked: string[];
    /** Whether some of that has no room for both, and shows theirs: an item's one class, a pixel. */
    onlyTheirs: boolean;
    /** Whether it could not be told what some of that is in theirs: all that it may be stays, whatever is answered. */
    unclear: boolean;
    /** The annotations with what one of the two decided there, and nothing of the other's. */
    keep: (side: Side, now: readonly Annotation[]) => Annotation[];
}

/** What both changed: what each has of it, nothing where it was deleted; `only` tells all of what there is one of. */
interface Choice extends Record<Side, Annotation[]> {
    labels: string[];
    only?: (annotation: Annotation) => boolean;
}

/** As it was read, to the last decimal: mine is the page's own copy. Its track may be one that a save gave it. */
function isUntouched(now: Annotation, was: Annotation): boolean {
    const { track_id: track, ...rest } = now;
    return !now.isPreannotation === !was.isPreannotation && contentOf([was.track_id == null ? rest : { ...rest, track_id: track }]) === contentOf([was]);
}

/** Mine beside theirs on one frame: a track is there once, and is of the one that is kept. */
function besideTheirs(own: Annotation): Annotation {
    const copy = structuredClone(own);
    delete copy.track_id;
    delete copy.id;
    return copy;
}

/** Only what is still there is taken away, and only for that does the other come back: whatever was made of it since stays. */
function keepOne(choices: readonly Choice[], tracked: ReadonlyMap<symbol, Annotation>, side: Side, now: readonly Annotation[]): Annotation[] {
    const there = new Map(now.map((each) => [shapeOf(each), each]));
    const [dropped, back] = [new Set<Annotation>(), [] as Annotation[]];
    for (const { only, ...choice } of choices) {
        const others = only ? now.filter(only) : choice[side === 'mine' ? 'theirs' : 'mine'].flatMap((each) => there.get(shapeOf(each)) ?? []);
        for (const other of others) dropped.add(other);
        if (only) back.push(...choice[side]);
        else if (others.length) back.push(...choice[side].filter((each) => !there.has(shapeOf(each))).map((each) => tracked.get(shapeOf(each)) ?? each));
    }
    const kept = now.filter((each) => !dropped.has(each));
    const tracks = new Set(kept.map(({ track_id }) => track_id));
    return [...kept.map((each) => {
        const own = tracked.get(shapeOf(each));
        if (!own || tracks.has(own.track_id)) return each;
        const again = { ...each, track_id: own.track_id };
        succeed(own, again);
        return again;
    }), ...back];
}

/** Two sides of one thing: the one that was changed, or both. */
type Decided = Side | 'both';
const decide = (mineChanged: boolean, theirsChanged: boolean, alike: boolean): Decided =>
    (!mineChanged ? 'theirs' : !theirsChanged || alike ? 'mine' : 'both');

/** What an item has one of, its class: `mine`, or theirs, or what is left where one of them took it away. */
function mergeOne(mine: readonly Annotation[], base: readonly Annotation[], theirs: readonly Annotation[]): { shown: readonly Annotation[]; decided: Decided } {
    const alike = (one: readonly Annotation[], other: readonly Annotation[]): boolean =>
        one.length === other.length && one.every((each) => other.some((there) => isSame(each, there)));
    const decided = decide(!alike(mine, base), !alike(theirs, base), alike(mine, theirs));
    return { decided, shown: decided === 'mine' || !theirs.length && decided === 'both' ? mine : theirs };
}

/** One object after another; `oneOnly` tells those of which an item has one, its class. */
export function mergeObjects(
    mine: readonly Annotation[], base: readonly Annotation[], theirs: readonly Annotation[],
    oneOnly: (annotation: Annotation) => boolean = () => false,
): Merged {
    const [annotations, choices, tracked] = [[] as Annotation[], [] as Choice[], new Map<symbol, Annotation>()];
    let [taken, gone, onlyTheirs, anyUnclear] = [0, 0, false, false];

    for (const task of new Set([...mine, ...theirs, ...base].filter(oneOnly).map((one) => one.task))) {
        const only = (one: Annotation): boolean => oneOnly(one) && one.task === task;
        const [own, was, other] = [mine, base, theirs].map((all) => all.filter(only));
        const { shown, decided } = mergeOne(own, was, other);
        annotations.push(...shown);
        if (shown === other && other.some((one) => !own.some((here) => isSame(one, here)))) taken++;
        if (shown === other && own.length && !other.length) gone++;
        if (decided !== 'both') continue;
        choices.push({ labels: [...own, ...other].map(({ label }) => label), mine: own, theirs: other, only });
        onlyTheirs ||= shown === other;
    }

    const [here, before, there] = [mine, base, theirs].map((all) => all.filter((one) => !oneOnly(one)));
    const [ownOf, theirsOf] = [new Map(here.map((own) => [shapeOf(own), own])), match(before, there)];
    const known = new Set(theirsOf.values());
    const come = new Set(there.filter((other) => !known.has(other)));
    const untouched = new Set(before.flatMap((was) => {
        const own = ownOf.get(shapeOf(was));
        return own && isUntouched(own, was) ? [own] : [];
    }));
    /** What was made here and is among theirs: both did the same, or it was merged and saved before. */
    const twins = new Set<Annotation>();
    for (const own of here) {
        const twin = untouched.has(own) ? undefined : [...come].find((other) => isSame(own, other));
        if (!twin) continue;
        twins.add(own);
        come.delete(twin);
        succeed(own, twin);
    }
    const { pairs, unclear } = guess(before.filter((was) => !theirsOf.has(was)), [...come]);
    for (const [was, other] of pairs) {
        const own = ownOf.get(shapeOf(was));
        if (own && twins.has(own)) continue;
        theirsOf.set(was, other);
        come.delete(other);
    }

    const theirTracks = new Set(there.map(({ track_id }) => track_id ?? null));
    /** What shows of one thing: mine, theirs, or both, which is asked about. */
    const settle = (own: Annotation | undefined, was: Annotation | undefined, other: Annotation | undefined): Annotation[] => {
        const isUnclear = was !== undefined && unclear.has(was);
        const alike = !isUnclear && (own && other ? isSame(own, other) : own === other);
        const decided = decide(!own || !untouched.has(own), !(other && was && isSame(other, was)), alike);
        // The page's own object where they are alike: what is selected stays so, and is what they have.
        if (own && other && (alike || decided === 'mine')) succeed(own, other);
        if (alike || decided === 'mine') return own ? [own] : [];
        if (other) taken++;
        else if (decided === 'theirs' && !isUnclear) gone++;
        if (decided === 'theirs') return other ? [other] : [];
        let shown = own;
        if (own?.track_id != null && theirTracks.has(own.track_id)) {
            shown = besideTheirs(own);
            tracked.set(shapeOf(shown), own);
        }
        const choice = { mine: shown ? [shown] : [], theirs: other ? [other] : [] };
        choices.push({ ...choice, labels: [own, other ?? (own ? undefined : was)].flatMap((one) => one?.label ?? []) });
        anyUnclear ||= isUnclear;
        return [...choice.mine, ...choice.theirs];
    };
    const settled = new Map<Annotation, Annotation[]>();
    for (const was of before) {
        const [own, other] = [ownOf.get(shapeOf(was)), theirsOf.get(was)];
        const shown = own && twins.has(own) ? [own] : settle(own, was, other);
        if (own) settled.set(own, shown);
        else annotations.push(...shown);
    }
    // New on one side stays; one track is one thing.
    for (const own of here) {
        if (settled.has(own)) continue;
        const other = twins.has(own) || own.track_id == null ? undefined : [...come].find((one) => one.track_id === own.track_id);
        if (other) come.delete(other);
        settled.set(own, other ? settle(own, undefined, other) : [own]);
    }
    // Of a crowd it is known how many are fewer, not which.
    const crowd = new Set([...unclear.values()].flat().filter((other) => come.has(other)));
    const leftAlone = [...unclear.keys()].filter((was) => untouched.has(ownOf.get(shapeOf(was)) ?? was));
    gone += Math.max(0, leftAlone.length - crowd.size);
    annotations.unshift(...here.flatMap((own) => settled.get(own) ?? []));
    annotations.push(...come);
    return {
        annotations, taken: taken + come.size, gone, onlyTheirs,
        unclear: anyUnclear,
        asked: choices.flatMap(({ labels }) => labels),
        keep: (side, now) => keepOne(choices, tracked, side, now),
    };
}
