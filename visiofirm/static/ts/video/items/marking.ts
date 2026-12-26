/** Marking events and segments on the timeline, going from one to the next, and deleting them. */
import { byId, requireId } from '../../core/dom.js';
import type { TaskDoc, TimestampedEvent } from '../../core/types.js';
import { vfConfirm } from '../../ui/dialog.js';
import { notify } from '../../ui/tray.js';
import { seek } from '../player.js';
import { frameNumber, lastIndex, nearestIndex, secondsOf } from '../state/clip.js';
import { selection } from '../state/selection.js';
import {
    beginSegment, canMark, defaultValues, isSameMark, itemStore, itemsOf, pickItem, pickedItem, putItems, segmentBegun, shownNumber,
    timelineTasks, type ItemKind,
} from './store.js';

/** How long the hint says where a jump went. */
const JUMP_HINT_MS = 1800;

function showHint(text: string): void {
    const hint = requireId('timeline-hint');
    hint.textContent = text;
    hint.hidden = false;
}

export function hideHint(): void {
    const hint = byId('timeline-hint');
    if (hint) hint.hidden = true;
}

const secondsAt = (frame: number): string => secondsOf(nearestIndex(frame)).toFixed(2);

/** The class to mark with: the label picked, when the task has it, else its first. */
function labelFor({ classes }: TaskDoc): string | null {
    return (classes.find(({ name }) => name === selection.className) ?? classes[0])?.name ?? null;
}

/** Put a new event or segment on the timeline, picked; null, and a note says why, when its task has no classes. */
function mark(kind: ItemKind, task: TaskDoc, frames: { frame: number; end_frame?: number }): TimestampedEvent | null {
    const label = labelFor(task);
    if (!label) {
        notify({ tone: 'warn', title: `The ${task.name ?? task.key} task has no classes`, body: 'Add a class in project settings first.' });
        return null;
    }
    const item: TimestampedEvent = {
        id: -Date.now(), task: task.key, kind, label, ...frames,
        values: defaultValues(task.key, label), schema_version: itemStore.schema?.version, origin: 'human',
    };
    putItems(kind, [...itemsOf(kind), item]);
    pickItem({ kind, item });
    return item;
}

/** Mark an event at the current frame. */
export function markEvent(): void {
    if (!canMark()) return;
    const task = timelineTasks('event')[0];
    if (!task) {
        notify({ tone: 'info', title: 'This project has no event task', body: 'Add an event task in project settings.' });
        return;
    }
    const item = mark('event', task, { frame: shownNumber() });
    if (item) notify({ tone: 'ok', title: `Event · ${item.label} at ${secondsAt(item.frame)} s` });
}

/** The segment's key is held: begin one at this frame. */
export function startSegment(): void {
    if (segmentBegun() !== null || !canMark() || !timelineTasks('segment').length) return;
    beginSegment(shownNumber());
    showHint(`Segment starts at frame ${shownNumber()}. Move to the end frame, then let go of the key or press Enter.`);
}

/** The key is let go: close the segment at the current frame. */
export function finishSegment(): void {
    const start = segmentBegun();
    if (start === null) return;
    beginSegment(null);
    hideHint();
    const task = timelineTasks('segment')[0];
    if (!task || !canMark()) return;
    // A tap without moving: up to the next frame, when there is one.
    const end = shownNumber() > start ? shownNumber() : start + 1;
    if (end > frameNumber(lastIndex())) {
        notify({ tone: 'warn', title: 'Move to a later frame while holding the key', body: 'A segment needs an end after its start.' });
        return;
    }
    const item = mark('segment', task, { frame: start, end_frame: end });
    if (item) notify({ tone: 'ok', title: `Segment · ${item.label} ${secondsAt(start)}–${secondsAt(end)} s` });
}

const marked = (): TimestampedEvent[] => (itemStore.loaded ? [...itemStore.events, ...itemStore.segments] : []);

/** Whether an event or a segment starts on another frame than the one shown. */
export const canJump = (): boolean => marked().some((item) => item.frame !== shownNumber());

/** Jump to the previous (-1) or next (1) event or segment, around the ends. */
export function jump(step: -1 | 1): void {
    const items = marked().sort((a, b) => a.frame - b.frame);
    const here = shownNumber();
    const target = step > 0
        ? items.find((item) => item.frame > here) ?? items[0]
        : items.reverse().find((item) => item.frame < here) ?? items[0];
    if (!target) return;
    seek(nearestIndex(target.frame));
    showHint(`Jumped to ${target.kind} · ${target.label} at frame ${target.frame}`);
    window.setTimeout(() => { if (segmentBegun() === null) hideHint(); }, JUMP_HINT_MS);
}

/** Delete the picked event or segment, once the person says so. */
export async function deleteSelectedItem(): Promise<void> {
    const picked = pickedItem();
    if (!picked || !canMark()) return;
    const { kind, item } = picked;
    const sure = await vfConfirm({
        title: `Delete this ${kind}?`,
        body: `${item.label} at frame ${item.frame}${kind === 'segment' && item.end_frame != null ? `–${item.end_frame}` : ''}`,
        confirm: `Delete ${kind}`,
        danger: true,
    });
    // Another one, or another video's, may be picked by now; one saved meanwhile is still the same.
    const now = pickedItem();
    if (!sure || !now || !isSameMark(now.item, item) || !canMark()) return;
    pickItem(null);
    putItems(kind, itemsOf(kind).filter((other) => other !== now.item));
}
