/** Letting go of a shape that is not finished. */
import { SHAPE_NAME, isBox, isDrawn, type Placed } from '../../core/annotypes/shapes.js';
import type { DraftAnnotation } from '../../core/types.js';
import { notify } from '../../ui/tray.js';
import { draftSteps } from '../shared/draftSteps.js';
import { editState } from '../shared/saves.js';
import { inView } from '../state/image.js';
import { filenameOf } from '../state/page.js';
import { inHand, setDraft } from '../state/tool.js';
import { viewport } from '../state/view.js';
import { resetKeypointsPlacement, resumePose, takeBackKeypoint } from './keypoints.js';

/** The points of the shape being drawn, one step back at a time. */
export const drawing = draftSteps({
    draft: () => inHand.draft,
    put: setDraft,
    pose: { takeBack: takeBackKeypoint, drop: resetKeypointsPlacement, resume: resumePose },
    moment: () => [inHand.tool, inView.editKey, inView.editKey && editState(inView.editKey)],
});

/** Whether a rectangle is a drawing, not a click. From far off, a large picture also takes one that is small on the screen. */
export const isDragged = (box: Placed): boolean => isDrawn(box, viewport.zoom) || (box.width > 5 && box.height > 5);

/** Whether there is work in it: one click is not worth a note. */
function holdsWork(draft: DraftAnnotation): boolean {
    if (isBox(draft)) return isDragged(draft);
    const placed = draft.type === 'keypoints' ? draft.keypoints?.filter(([, , v]) => v > 0) : draft.points;
    return (placed?.length ?? 0) > 1;
}

/** Drop the shape being drawn, as another image or task is about to be in hand; a note says so. */
export function dropDraft(goingTo: 'image' | 'task'): void {
    const { draft } = inHand;
    resetKeypointsPlacement();
    setDraft(null);
    if (!draft || !holdsWork(draft)) return;
    // A box ends with the drag, the others with a key.
    const [name, ending] = isBox(draft) ? [SHAPE_NAME.rect, 'let go of the button'] : [SHAPE_NAME[draft.type], 'Enter does it'];
    notify({
        tone: 'warn', title: `The ${name} on ${filenameOf(inView.url)} was not finished`,
        body: `It is gone, as you went to another ${goingTo}. Finish a shape first: ${ending}.`,
    });
}
