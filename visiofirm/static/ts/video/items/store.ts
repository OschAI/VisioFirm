/** The open video's own answers: its fields, and the events and segments on its timeline. */
import { isTimeline } from '../../core/annotypes/registry.js';
import { isJson } from '../../core/json.js';
import type { AttributeDef, JsonValue, TaskDoc, TimestampedEvent } from '../../core/types.js';
import { ItemResponseStore } from '../../editor/shared/itemResponse.js';
import { clip, frameNumber } from '../state/clip.js';
import { inView } from '../state/frames.js';
import { projectName, writable } from '../state/page.js';
import { requestTimeline } from '../state/redraw.js';

export type ItemKind = 'event' | 'segment';

export const itemStore = new ItemResponseStore({ project: projectName, kind: 'video', itemName: () => clip.name });

/** What is on the timeline may be changed: it is here, and the person may. */
export const canMark = (): boolean => itemStore.loaded && itemStore.writable && writable;
export const itemsOf = (kind: ItemKind): TimestampedEvent[] => (kind === 'event' ? itemStore.events : itemStore.segments);
export const shownNumber = (): number => frameNumber(inView.index);

/** Timeline event and segment tasks of the current schema. */
export const timelineTasks = (kind?: ItemKind): TaskDoc[] =>
    (itemStore.schema?.tasks ?? []).filter((task) => isTimeline(task.type) && (!kind || task.type === kind));
/** Whether the video has anything of its own to answer. */
export const hasAnswers = (): boolean => itemStore.hasFields || timelineTasks().length > 0;

export const taskByKey = (key: string): TaskDoc | undefined => itemStore.schema?.tasks.find((task) => task.key === key);
export const classAttributes = (taskKey: string, label: string): AttributeDef[] =>
    taskByKey(taskKey)?.classes.find(({ name }) => name === label)?.attributes ?? [];

/** The values a new event or segment of a class begins with. */
export function defaultValues(taskKey: string, label: string): Record<string, JsonValue> {
    const values: Record<string, JsonValue> = {};
    for (const defn of classAttributes(taskKey, label)) {
        if (defn.default !== null && isJson(defn.default)) values[defn.key] = defn.default;
    }
    return values;
}

/** Leave these on the timeline: `origin` says to who listens to the store what kind of change it was. */
export function putItems(kind: ItemKind, items: TimestampedEvent[], origin = 'timeline'): void {
    itemStore.setTimeline(kind === 'event' ? items : itemStore.events, kind === 'segment' ? items : itemStore.segments, origin);
}

// ---------------------------------------------------------------- the one picked

let picked: { kind: ItemKind; item: TimestampedEvent } | null = null;
const listeners: Array<() => void> = [];

export const pickedItem = (): Readonly<typeof picked> => picked;

/** Hear of another event or segment being picked. */
export function onPicked(listener: () => void): void {
    listeners.push(listener);
}

/** Pick an event or a segment, or none. */
export function pickItem(next: typeof picked): void {
    picked = next;
    requestTimeline();
    for (const listener of listeners) listener();
}

/** Whether two are the same mark, one perhaps as the server gave it back. */
export const isSameMark = (a: TimestampedEvent, b: TimestampedEvent): boolean =>
    a.task === b.task && a.label === b.label && a.frame === b.frame && (a.end_frame ?? null) === (b.end_frame ?? null);

/** A save puts the server's list in place of ours, in the order of the frames: the one picked is found in it again. */
export function followPicked(): void {
    if (!picked) return;
    const items = itemsOf(picked.kind);
    if (items.includes(picked.item)) return;
    const { kind, item } = picked;
    const same = items.find((other) => isSameMark(other, item));
    if (same) picked = { kind, item: same };
    else pickItem(null);
}

// ---------------------------------------------------------------- the segment being held

/** Where a held segment began, in frame numbers; null when no segment is being drawn. */
let begun: number | null = null;
export const segmentBegun = (): number | null => begun;

export function beginSegment(at: number | null): void {
    begun = at;
    requestTimeline();
}
