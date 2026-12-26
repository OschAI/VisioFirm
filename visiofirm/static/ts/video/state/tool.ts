/** The tool in hand, and the shape being drawn with it. */
import type { DraftAnnotation, Point } from '../../core/types.js';
import { requestDraw } from './redraw.js';

export type Tool = 'rect' | 'polygon' | 'select' | 'keypoints';

interface InHand {
    tool: Tool;
    /** The shape being drawn: it is not on the frame yet. */
    draft: DraftAnnotation | null;
    /** Where the pointer is, for the next line of an outline. */
    pointer: Point | null;
}

const state: InHand = { tool: 'select', draft: null, pointer: null };

export const inHand: Readonly<InHand> = state;

export function takeTool(tool: Tool): void {
    state.tool = tool;
    requestDraw();
}

/** The shape being drawn, none, or the same one with more of it drawn. */
export function setDraft(draft: DraftAnnotation | null): void {
    state.draft = draft;
    state.pointer = null;
    requestDraw();
}

export function pointAt(at: Point): void {
    state.pointer = at;
    requestDraw();
}
