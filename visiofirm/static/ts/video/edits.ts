/** Every way the shown frame's annotations are edited, each with its way back. */
import { copyShapes, sameShape } from '../core/annotypes/identity.js';
import type { Annotation } from '../core/types.js';
import { deleteConfirmed } from '../ui/preferenceForm.js';
import { notify, type Note } from '../ui/tray.js';
import type { Turn } from '../editor/shared/conflict.js';
import { changeInPlace, type Change } from './state/change.js';
import { frameNumber } from './state/clip.js';
import { annotationsOn, inView, markEdited, setOn, setShown } from './state/frames.js';
import { select, selectDrawn, selection } from './state/selection.js';
import { rejoinTracks } from './tracks.js';

/**
 * A state of a frame, and when it was kept: the last thing done is undone first. Beside a merge with somebody
 * else's save, `turnOver` is what else the step over it does.
 */
interface State { at: number; annotations: Annotation[]; turnOver?: Turn }
/** For each frame, by its index, its earlier states; and what undo took back, which a new edit clears. */
type Stacks = State[][];
let undoStacks: Stacks = [];
let redoStacks: Stacks = [];

/** Takes an edit back, and gives the way to make it again; null when it could not. */
export type Back = () => Promise<Back | null>;
/** The edits of whole tracks, which are on many frames: they are undone from any of them. */
interface TrackEdit { at: number; back: Back }
let undoTracks: TrackEdit[] = [];
let redoTracks: TrackEdit[] = [];
/** One of them is being taken back, which takes the server. */
let isTurning = false;
let clock = 0;

const listeners: Array<() => void> = [];
/** Hear of the shown frame being edited by the person, as the side panel does. */
export function onEdit(listener: () => void): void {
    listeners.push(listener);
}

/** Keep the shown frame as it is, to come back to: before each edit. */
export function pushToUndoStack(): void {
    (undoStacks[inView.index] ??= []).push(stateOf(inView.annotations));
    delete redoStacks[inView.index];
    redoTracks = [];
}

const stateOf = (annotations: Annotation[], turnOver?: Turn): State => ({ at: ++clock, annotations: copyShapes(annotations), turnOver });

/** A whole track was edited; `back` undoes it. */
export function trackEdited(back: Back): void {
    undoTracks.push({ at: ++clock, back });
    redoTracks = [];
    redoStacks = [];
}

/** The shown frame was edited: it is to be saved, and looks different. */
export function edited(): void {
    markEdited();
    for (const listener of listeners) listener();
}

/** Take the last edit of a whole track from one stack, and leave its opposite on the other. */
async function turn(from: TrackEdit[], to: TrackEdit[]): Promise<void> {
    const edit = from.at(-1);
    if (!edit) return;
    isTurning = true;
    try {
        const back = await edit.back();
        // Another video may be open by now, with no way back to this.
        const at = from.indexOf(edit);
        if (!back || at < 0) return;
        from.splice(at, 1);
        to.push({ at: ++clock, back });
    } finally {
        isTurning = false;
    }
}

let ended: Note | null = null;
/** There is nothing left to undo, or to redo, in reach of this frame: said once, however long the key is held. */
function sayEnd(what: 'undo' | 'redo', stacks: Stacks): void {
    if (ended?.element.isConnected) return;
    const elsewhere = stacks.some((states) => states.length > 0);
    ended = notify({ tone: 'info', title: `Nothing more to ${what} on this frame`, body: elsewhere ? `Go to another frame to ${what} what you did there.` : undefined });
}

/** Take the shown frame's last state from one stack, and leave what it was on the other. A whole track edited since goes first. */
function swap(what: 'undo' | 'redo', from: Stacks, to: Stacks, fromTracks: TrackEdit[], toTracks: TrackEdit[]): void {
    if (isTurning) return;
    const states = from[inView.index];
    if ((fromTracks.at(-1)?.at ?? 0) > (states?.at(-1)?.at ?? 0)) {
        void turn(fromTracks, toTracks);
        return;
    }
    const last = states?.pop();
    if (!last) {
        sayEnd(what, from);
        return;
    }
    const { annotations: state, turnOver } = last;
    (to[inView.index] ??= []).push(stateOf(inView.annotations, turnOver?.()));
    rejoinTracks(state);
    const same = sameShape(state, selection.annotation);
    setShown(state);
    select(same);
    edited();
}

export const undo = (): void => swap('undo', undoStacks, redoStacks, undoTracks, redoTracks);
export const redo = (): void => swap('redo', redoStacks, undoStacks, redoTracks, undoTracks);

/** The frames were read again: only where `stays` says so is there still a way back. */
export function keepStacks(stays: (index: number) => boolean): void {
    const kept = (stacks: Stacks): Stacks => stacks.map((states, index) => (stays(index) ? states : []));
    undoStacks = kept(undoStacks);
    redoStacks = kept(redoStacks);
}

/** Another video: there is no way back to what was done in the one before. */
export function forgetEdits(): void {
    [undoStacks, redoStacks, undoTracks, redoTracks] = [[], [], [], []];
}

/** Both ways, a frame's states are changed as it was itself. */
export function changeStates(index: number, change: Change): void {
    for (const stacks of [undoStacks, redoStacks]) for (const { annotations } of stacks[index] ?? []) changeInPlace(annotations, change);
}

/** A shape just drawn goes on the frame, selected. */
export function addShape(shape: Annotation): void {
    pushToUndoStack();
    inView.annotations.push(shape);
    selectDrawn(shape);
    edited();
}

/** Put these on a frame in place of what it has; `turnOver` goes with the way back over a merge. */
export function replaceOn(index: number, annotations: Annotation[], turnOver?: Turn): void {
    (undoStacks[index] ??= []).push(stateOf(annotationsOn(index), turnOver));
    delete redoStacks[index];
    setOn(index, annotations);
    if (selection.annotation && !inView.annotations.includes(selection.annotation)) select(null);
    markEdited(index);
    for (const listener of listeners) listener();
}

export async function deleteSelected(): Promise<void> {
    const { annotation } = selection;
    if (!annotation || !inView.annotations.includes(annotation) || !(await deleteConfirmed(annotation.label))) return;
    // Another frame, or its state before, may be in view by now.
    const at = inView.annotations.indexOf(annotation);
    if (at < 0) return;
    pushToUndoStack();
    inView.annotations.splice(at, 1);
    select(null);
    edited();
}

/** A shape the person corrected is theirs now: a keyframe, no longer a proposal. */
export function claim(annotation: Annotation): void {
    annotation.isPreannotation = false;
    delete annotation.confidence;
    delete annotation.origin;
}

function addCopy(annotation: Annotation): void {
    const copy = structuredClone(annotation);
    claim(copy);
    delete copy.id;
    delete copy.track_id;
    pushToUndoStack();
    inView.annotations.push(copy);
    select(copy);
    edited();
}

export function duplicateSelected(): void {
    if (selection.annotation) addCopy(selection.annotation);
}

let copied: Annotation | null = null;
export const canPaste = (): boolean => copied !== null;

export function copySelected(): void {
    copied = structuredClone(selection.annotation);
}

export function paste(): void {
    if (copied) addCopy(copied);
}

/** Make the selected tracked (or interpolated) object a keyframe on this frame. */
export function makeKeyframe(): void {
    const { annotation } = selection;
    if (!annotation?.isPreannotation || !inView.annotations.includes(annotation)) return;
    pushToUndoStack();
    claim(annotation);
    edited();
    notify({ tone: 'ok', title: `Frame ${frameNumber(inView.index)} is a keyframe for ${annotation.label}` });
}
