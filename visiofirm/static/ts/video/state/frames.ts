/** The annotations of the open video, frame by frame, and the frame that is shown. */
import type { Annotation } from '../../core/types.js';
import { requestDraw, requestPlayhead, requestTimeline } from './redraw.js';

interface Frames {
    /** The shown frame, which edits go to. */
    index: number;
    /** The annotations of the shown frame: the same array as its own in `all`. */
    annotations: Annotation[];
    /** Those of each frame, by its index. */
    all: Annotation[][];
    /** The frames edited since the last save. */
    unsaved: ReadonlySet<number>;
    /** Another number after each change of any of them. */
    version: number;
}

const unsaved = new Set<number>();
const state: Frames = { index: 0, annotations: [], all: [], unsaved, version: 0 };
/** Counts the edits, and for each frame the count at its last one. */
let edits = 0;
let lastEdit: number[] = [];

export const inView: Readonly<Frames> = state;

type Listener = () => void;
const heard: { edited: Listener[]; read: Listener[] } = { edited: [], read: [] };
/** Hear of a frame being edited: it is one more to save. */
export const onEdited = (listener: Listener): void => void heard.edited.push(listener);
/** Hear of the annotations being read, again too. */
export const onRead = (listener: Listener): void => void heard.read.push(listener);

export const annotationsOn = (index: number): Annotation[] => state.all[index] ?? [];

/** Frames look different, on the canvas and the timeline: to call after changing an annotation in place. */
export function annotationsChanged(): void {
    state.version++;
    requestDraw();
    requestTimeline();
}

function show(index: number): void {
    state.index = index;
    state.annotations = state.all[index] ??= [];
}

/** Show another frame; false when it is the one shown. */
export function showFrame(index: number): boolean {
    if (index === state.index) return false;
    show(index);
    requestDraw();
    requestPlayhead();
    return true;
}

/** Put these on the shown frame, in place of what is there. */
export function setShown(annotations: Annotation[]): void {
    state.all[state.index] = annotations;
    show(state.index);
    annotationsChanged();
}

/** Put these on a frame, shown or not. */
export function setOn(index: number, annotations: Annotation[]): void {
    state.all[index] = annotations;
    show(state.index);
    annotationsChanged();
}

/** Frames were edited, or the shown one: they are to be saved. */
export function markEdited(...indexes: number[]): void {
    edits++;
    for (const index of indexes.length ? indexes : [state.index]) {
        unsaved.add(index);
        lastEdit[index] = edits;
    }
    annotationsChanged();
    for (const listener of heard.edited) listener();
}

/** The frames edited since the last save, or these of them, which from now on are on their way. */
export function takeUnsaved(only: readonly number[] = [...unsaved]): readonly number[] {
    for (const index of only) unsaved.delete(index);
    return only;
}

/** The annotations of every frame, as the server has them. */
export function setAll(all: Annotation[][]): void {
    state.all = all;
    show(state.index);
    annotationsChanged();
    for (const listener of heard.read) listener();
}

/** Let go of what is not saved of a frame. */
export function dropEdits(index: number): void {
    unsaved.delete(index);
}

/** A moment, for `editedAfter`. */
export const editsNow = (): number => edits;
export const editedAfter = (index: number, moment: number): boolean => (lastEdit[index] ?? 0) > moment;

export function clearFrames(): void {
    unsaved.clear();
    lastEdit = [];
    state.index = 0;
    setAll([]);
}
