/** The rows of the timeline: one for each track, with a lane for each of its attributes, then one for each event and segment task. */
import type { Annotation, AttributeDef } from '../../core/types.js';
import { itemStore, timelineTasks, type ItemKind } from '../items/store.js';
import { inView } from '../state/frames.js';
import { schemaOf } from '../state/page.js';
import { trackNumber, trackOf, tracksVersion } from '../state/tracks.js';

export const RULER = 22;
export const ROW = 18;
const LANE = 15;
const ITEM_LANE = 22;

/** Frames by index, the end not included. */
export interface Span {
    start: number;
    end: number;
}

export interface LaneSegment extends Span {
    value: unknown;
}

export interface AttributeLane {
    trackId: number;
    key: string;
    scope: 'track' | 'frame';
    defn: AttributeDef;
    y: number;
    height: number;
    segments: LaneSegment[];
}

export interface TrackRow {
    /** Null for objects without a track yet. */
    trackId: number | null;
    label: string;
    kind: string;
    /** The 3 of "box #3"; undefined without a track. */
    number: number | undefined;
    y: number;
    height: number;
    /** The frames that have it, in order. */
    frames: number[];
    /** Those a person drew it on. */
    keyframes: number[];
    /** Those it was tracked through. */
    tracked: Span[];
    lanes: AttributeLane[];
}

/** What a track is called: "box #3". */
export const nameOf = ({ label, number }: Pick<TrackRow, 'label' | 'number'>): string => (number ? `${label} #${number}` : label);

export interface ItemRow {
    task: string;
    kind: ItemKind;
    name: string;
    y: number;
    height: number;
}

export interface Layout {
    rows: TrackRow[];
    itemRows: ItemRow[];
    height: number;
}

/** What a row is made from: for each of its frames, the annotation that speaks for it, a person's before a proposal. */
interface Group {
    first: Annotation;
    frames: number[];
    chosen: Annotation[];
    keyframes: number[];
    tracked: Span[];
}

function add(group: Group, annotation: Annotation, index: number): void {
    const last = group.frames.length - 1;
    if (group.frames[last] !== index) {
        group.frames.push(index);
        group.chosen.push(annotation);
    } else if (group.chosen[last].isPreannotation && !annotation.isPreannotation) {
        group.chosen[last] = annotation;
    }
    if (annotation.isPreannotation) {
        const run = group.tracked.at(-1);
        if (run && run.end >= index) run.end = index + 1;
        else group.tracked.push({ start: index, end: index + 1 });
    } else if (group.keyframes.at(-1) !== index) {
        group.keyframes.push(index);
    }
}

function groups(): Group[] {
    // By the track, or without one by class and type.
    const byRow = new Map<number | string, Group>();
    inView.all.forEach((annotations, index) => {
        for (const annotation of annotations) {
            const key = annotation.track_id ?? `${annotation.label}:${annotation.type}`;
            let group = byRow.get(key);
            if (!group) {
                group = { first: annotation, frames: [], chosen: [], keyframes: [], tracked: [] };
                byRow.set(key, group);
            }
            add(group, annotation, index);
        }
    });
    return [...byRow.values()].sort((a, b) => a.frames[0] - b.frames[0] || a.first.label.localeCompare(b.first.label));
}

const isSame = (a: unknown, b: unknown): boolean =>
    a === b || (typeof a === 'object' && typeof b === 'object' && JSON.stringify(a) === JSON.stringify(b));

/** The values of a per-frame attribute, one after another; a proposal without one goes on with the last. */
function valuesOf({ frames, chosen }: Group, key: string): LaneSegment[] {
    const segments: LaneSegment[] = [];
    chosen.forEach((annotation, place) => {
        const has = annotation.attributes !== undefined && Object.hasOwn(annotation.attributes, key);
        const now = segments.at(-1);
        if (now && !has && annotation.isPreannotation) return;
        const value = has ? annotation.attributes?.[key] : undefined;
        if (now && isSame(now.value, value)) return;
        if (now) now.end = frames[place];
        segments.push({ start: frames[place], end: (frames.at(-1) ?? 0) + 1, value });
    });
    return segments;
}

function lanesOf(group: Group, y: number): AttributeLane[] {
    const { track_id: trackId, label } = group.first;
    if (trackId == null) return [];
    const [start, end] = [group.frames[0], (group.frames.at(-1) ?? 0) + 1];
    return (schemaOf(label)?.attributes ?? []).map((defn, place) => {
        const scope = defn.scope === 'track' ? 'track' : 'frame';
        return {
            trackId, key: defn.key, scope, defn, y: y + ROW + place * LANE, height: LANE,
            segments: scope === 'track' ? [{ start, end, value: trackOf(group.first)?.attributes[defn.key] }] : valuesOf(group, defn.key),
        };
    });
}

function build(): Layout {
    let y = RULER + 4;
    const rows = groups().map((group): TrackRow => {
        const { first, frames, keyframes, tracked } = group;
        const lanes = lanesOf(group, y);
        const height = ROW + lanes.length * LANE;
        const row = { trackId: first.track_id ?? null, label: first.label, kind: first.type, number: trackNumber(first), y, height, frames, keyframes, tracked, lanes };
        y += height;
        return row;
    });
    const itemRows = timelineTasks().flatMap(({ key, type, name }): ItemRow[] => {
        if (type !== 'event' && type !== 'segment') return [];
        const row: ItemRow = { task: key, kind: type, name: name ?? key, y: y + 4, height: ITEM_LANE };
        y += 4 + ITEM_LANE;
        return [row];
    });
    return { rows, itemRows, height: y + 6 };
}

let kept: { layout: Layout; of: readonly unknown[] } | null = null;

/** The rows as they are now: made again only when what they are made from changed, as a long video has a million annotations. */
export function timelineLayout(): Layout {
    const of = [inView.version, tracksVersion(), itemStore.schema];
    if (!kept || kept.of.some((part, place) => part !== of[place])) kept = { layout: build(), of };
    return kept.layout;
}
