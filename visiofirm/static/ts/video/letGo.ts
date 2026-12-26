/** What the pointer has hold of, and letting go of it: when the button is, and before something else is in hand. */
import { SHAPE_NAME, isBox, isDrawn } from '../core/annotypes/shapes.js';
import type { DraftAnnotation } from '../core/types.js';
import { draftSteps } from '../editor/shared/draftSteps.js';
import type { Gesture, PointerAt } from '../editor/shared/gesture.js';
import { notify } from '../ui/tray.js';
import { resumePose, stopPlacing, stopPose, takeBackKeypoint } from './keypoints.js';
import { clip, frameNumber } from './state/clip.js';
import { editsNow, inView } from './state/frames.js';
import { inHand, setDraft } from './state/tool.js';
import { viewport } from './state/view.js';

/** The points of the shape being drawn, one step back at a time. */
export const drawing = draftSteps({
    draft: () => inHand.draft,
    put: setDraft,
    pose: { takeBack: takeBackKeypoint, drop: stopPose, resume: resumePose },
    moment: () => [inHand.tool, clip.id, inView.index, editsNow()],
});

let gesture: Gesture | null = null;

export const isHolding = (): boolean => gesture !== null;

export function hold(next: Gesture | null): void {
    gesture = next;
}

export const goOn = (at: PointerAt): void => gesture?.move(at);

/** The button was let go: what the gesture did is done. */
export function release(): void {
    const held = gesture;
    gesture = null;
    held?.end?.();
}

/** Whether there is work in it: one click is not worth a note. */
function holdsWork(draft: DraftAnnotation): boolean {
    if (isBox(draft)) return isDrawn(draft, viewport.zoom);
    const placed = draft.type === 'keypoints' ? draft.keypoints?.filter(([, , v]) => v > 0) : draft.points;
    return (placed?.length ?? 0) > 1;
}

/** Drop the shape being drawn; a drag of another ends where it is. */
export function drop(): void {
    stopPlacing();
    setDraft(null);
    release();
}

/** The same before another frame or video is in hand; a note says so of a shape with work in it. */
export function letGo(goingTo: 'frame' | 'video'): void {
    const { draft } = inHand;
    drop();
    if (!draft || !holdsWork(draft)) return;
    const [name, ending] = isBox(draft) ? [SHAPE_NAME.rect, 'let go of the button'] : [SHAPE_NAME[draft.type], 'Enter does it'];
    notify({
        tone: 'warn', title: `The ${name} on frame ${frameNumber(inView.index)} of ${clip.name} was not finished`,
        body: `It is gone, as you went to another ${goingTo}. Finish a shape first: ${ending}.`,
    });
}
