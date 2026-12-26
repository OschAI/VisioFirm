/** The tool in hand, and the shape being drawn with it. */
import type { Tool } from '../../core/annotypes/registry.js';
import type { DraftAnnotation } from '../../core/types.js';
import { requestDraw, requestMoving } from './redraw.js';

interface InHand {
    tool: Tool;
    /** The shape being drawn: it is not on the image yet. */
    draft: DraftAnnotation | null;
}

const state: InHand = { tool: 'rect', draft: null };

export const inHand: Readonly<InHand> = state;

export function takeTool(tool: Tool): void {
    state.tool = tool;
    requestDraw();
}

/** The shape being drawn, none, or the same one with more of it drawn. */
export function setDraft(draft: DraftAnnotation | null): void {
    state.draft = draft;
    requestMoving();
}
