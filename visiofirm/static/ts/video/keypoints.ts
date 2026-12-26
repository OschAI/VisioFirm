/**
 * Placing a keypoint pose on a video frame: click each joint in template
 * order; keys mark it occluded, skip it, go to the next point and finish.
 */
import { keypointName, updateKeypointsBox } from '../core/annotypes/keypoints.js';
import { isPose, type PoseShape } from '../core/annotypes/shapes.js';
import { h, requireId } from '../core/dom.js';
import { did } from '../core/tourHooks.js';
import type { DraftAnnotation, Keypoint, Point, Skeleton } from '../core/types.js';
import { keypointKeyHints } from '../editor/shared/keypointHints.js';
import type { KeyLayer } from '../ui/keyboard/actions.js';
import { addShape } from './edits.js';
import { schemaOf, tasks } from './state/page.js';
import { select, selection } from './state/selection.js';
import { inHand, setDraft } from './state/tool.js';
import { onPicture } from './state/view.js';

const START = { index: 0, occluded: false, last: -1 };
/** The joint to place next, whether it will be occluded, and the one just placed, which the key for that still changes; -1 for none. */
const placing = { ...START };

/** The joints placed, in their order. */
let placed: number[] = [];

const draftPose = (): PoseShape | null => (inHand.draft && isPose(inHand.draft) ? inHand.draft : null);
const skeletonOf = (label: string): Skeleton | null => schemaOf(label)?.skeleton ?? null;
const labelToDraw = (): string => selection.className ?? tasks[0]?.classes[0] ?? '';

export const isPlacingKeypoints = (): boolean => draftPose() !== null;

/** Begin with the first joint again; what was placed is let go of by whoever holds the draft. */
export function stopPlacing(): void {
    Object.assign(placing, START);
    placed = [];
}

function hintFor(draft: PoseShape | null): HTMLElement[] {
    if (!draft) {
        const label = labelToDraw();
        const skeleton = skeletonOf(label);
        const first = skeleton ? keypointName(skeleton, 0) : 'the first point';
        const total = skeleton ? ` (1 / ${skeleton.points.length})` : '';
        return [h('strong', {}, `Placing: ${first}${total}${label ? ` · ${label}` : ''}. Click the frame to place it.`)];
    }
    const skeleton = skeletonOf(draft.label);
    const count = draft.keypoints.length;
    const total = skeleton?.points.length ?? 0;
    const name = skeleton ? keypointName(skeleton, Math.min(placing.index, total - 1)) : `point ${count + 1}`;
    const counter = skeleton ? `${Math.min(placing.index + 1, total || count)} / ${total}` : `${count} placed`;
    return [
        h('strong', {}, `Placing: ${name} (${counter}).`),
        keypointKeyHints(),
        h('span', { class: 'keypoints-hint__keys' }, 'Drag any point later; the box follows.'),
        ...(placing.occluded ? [h('span', { class: 'keypoints-hint__pending' }, 'Next point will be occluded.')] : []),
    ];
}

/** Say which joint comes next, while one is to be placed. */
export function updateKeypointsHint(): void {
    const hint = requireId('keypoints-hint');
    const draft = draftPose();
    hint.hidden = !draft && (inHand.tool !== 'keypoints' || selection.annotation !== null);
    hint.replaceChildren(...(hint.hidden ? [] : hintFor(draft)));
}

function advance(draft: PoseShape, skeleton: Skeleton): void {
    placing.index += 1;
    if (placing.index >= skeleton.points.length) finish();
    else updateKeypointsHint();
}

function begin(): PoseShape {
    const label = labelToDraw();
    const keypoints = (skeletonOf(label)?.points ?? []).map((): Keypoint => [0, 0, 0]);
    select(null);
    stopPlacing();
    return { type: 'keypoints', label, rotation: 0, isPreannotation: false, keypoints, points: [] };
}

/** A click on the frame with the keypoints tool in hand. */
export function pressKeypoints(at: Point): void {
    const draft = draftPose() ?? begin();
    const skeleton = skeletonOf(draft.label);
    const point = onPicture(at);
    draft.keypoints[placing.index] = [point.x, point.y, placing.occluded ? 1 : 2];
    placing.last = placing.index;
    placed.push(placing.index);
    placing.occluded = false;
    updateKeypointsBox(draft);
    setDraft(draft);
    if (skeleton) {
        advance(draft, skeleton);
    } else {
        placing.index = draft.keypoints.length;
        updateKeypointsHint();
    }
}

/** Let go of the pose being placed. */
export function stopPose(): void {
    stopPlacing();
    setDraft(null);
    updateKeypointsHint();
}

/** Take the joint placed last back, to place it again; without another there is no pose. */
export function takeBackKeypoint(): void {
    const draft = draftPose();
    const index = placed.pop();
    if (!draft || index === undefined || !placed.length) {
        stopPose();
        return;
    }
    if (skeletonOf(draft.label)) draft.keypoints[index] = [0, 0, 0];
    else draft.keypoints.length = index;
    goOnWith(draft, index);
}

/** Go on with a pose that was dropped, after its last joint. */
export function resumePose(draft: DraftAnnotation): void {
    placed = (draft.keypoints ?? []).flatMap(([, , v], index) => (v > 0 ? [index] : []));
    goOnWith(draft, (placed.at(-1) ?? -1) + 1);
}

/** The joint at `index` is the next to place. */
function goOnWith(draft: DraftAnnotation, index: number): void {
    Object.assign(placing, { index, occluded: false, last: placed.at(-1) ?? -1 });
    updateKeypointsBox(draft);
    setDraft(draft);
    updateKeypointsHint();
}

/** End the pose being placed: with a joint on it, it goes on the frame. */
function finish(): void {
    const draft = draftPose();
    stopPlacing();
    setDraft(null);
    if (draft?.keypoints.some(([, , v]) => v > 0)) {
        updateKeypointsBox(draft);
        addShape(draft);
        select(draft);
        did('drawn');
    }
    updateKeypointsHint();
}

/** Make the point just placed occluded (or visible again); before one is placed, the next. */
export function toggleOccluded(): void {
    const draft = draftPose();
    const last = draft?.keypoints[placing.last];
    if (draft && last) {
        last[2] = last[2] === 2 ? 1 : 2;
        updateKeypointsBox(draft);
        setDraft(draft);
    } else {
        placing.occluded = !placing.occluded;
    }
    updateKeypointsHint();
}

/** Leave the point being placed unlabelled and go to the next. */
export function skipKeypoint(): void {
    const draft = draftPose();
    if (draft && skeletonOf(draft.label)) draft.keypoints[placing.index] = [0, 0, 0];
    nextKeypoint();
}

/** Go to the next point as it is; without a template there is none, so the pose is finished. */
function nextKeypoint(): void {
    placing.last = -1;
    const draft = draftPose();
    const skeleton = draft && skeletonOf(draft.label);
    if (draft && skeleton) advance(draft, skeleton);
    else finish();
}

/** Tab and Enter while a pose is being placed. */
export const keypointsKeys: KeyLayer = (combo) => {
    if (!isPlacingKeypoints()) return false;
    if (combo === 'tab') nextKeypoint();
    else if (combo === 'enter') finish();
    else return false;
    return true;
};
