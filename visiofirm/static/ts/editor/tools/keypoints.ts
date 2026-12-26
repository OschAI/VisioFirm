/**
 * Placing a keypoint pose on the canvas: click each joint in template order;
 * keys mark it occluded, skip it, go to the next point and finish.
 *
 * The draft is `inHand.draft` until its last point is placed or
 * the person finishes it; then it becomes an annotation and is selected.
 */
import type { KeyLayer } from '../../ui/keyboard/actions.js';
import { updateKeypointsBox, keypointName } from '../../core/annotypes/keypoints.js';
import { pushToUndoStack } from '../annotations.js';
import { clampToImageBounds } from '../geometry.js';
import { h } from '../../core/dom.js';
import { keypointKeyHints } from '../shared/keypointHints.js';
import { addAnnotations } from '../state/image.js';
import { select, selectDrawn, selectPoint, selection } from '../state/selection.js';
import { claim, work } from '../state/task.js';
import { inHand, setDraft } from '../state/tool.js';
import { refreshObjectPanel } from '../panels/object.js';
import { did } from '../../core/tourHooks.js';
import type { DraftAnnotation, Keypoint, Point, Skeleton } from '../../core/types.js';

let placingIndex = 0;
let pendingOccluded = false;
let justPlaced = false;
let lastPlaced = -1;
/** The points placed, in their order. */
let placed: number[] = [];

const draftKeypoints = (): Keypoint[] | null => (
    inHand.draft?.type === 'keypoints' ? (inHand.draft.keypoints ?? null) : null
);

function draftSkeleton(label: string): Skeleton | null {
    const schema = work.task.class_schemas?.[label];
    return schema?.skeleton ?? null;
}

function draftLabel(): string {
    return selection.className ?? work.task.classes[0] ?? '';
}

/** Start over: no point being placed. */
export function resetKeypointsPlacement(): void {
    placingIndex = 0;
    pendingOccluded = false;
    justPlaced = false;
    lastPlaced = -1;
    placed = [];
    if (inHand.draft?.type === 'keypoints') setDraft(null);
    updateKeypointsHint();
}

/** Whether the keypoints tool is placing a pose now. */
export function isPlacingKeypoints(): boolean {
    return inHand.tool === 'keypoints' || inHand.draft?.type === 'keypoints';
}

/** Whether a pose has its first point, so the next one can be skipped. */
export const isPoseStarted = (): boolean => draftKeypoints() !== null;

/** The hint card over the canvas, updated for the point being placed. */
export function updateKeypointsHint(): void {
    const hint = document.getElementById('keypoints-hint');
    if (!hint) return;
    const draft = inHand.draft?.type === 'keypoints' ? inHand.draft : null;
    const placing = Boolean(draft) || (inHand.tool === 'keypoints' && !selection.annotation);
    if (!placing) {
        hint.hidden = true;
        hint.replaceChildren();
        return;
    }
    hint.hidden = false;
    const kps = draft?.keypoints ?? [];
    if (!draft) {
        const label = draftLabel();
        const skeleton = draftSkeleton(label);
        const first = skeleton ? keypointName(skeleton, 0) : 'the first point';
        const total = skeleton ? ` (1 / ${skeleton.points.length})` : '';
        hint.replaceChildren(
            h('strong', {}, `Placing: ${first}${total}${label ? ` · ${label}` : ''}. Click the image to place it.`),
            keypointKeyHints(),
        );
        if (pendingOccluded) {
            hint.append(h('span', { class: 'keypoints-hint__pending' }, 'Next point will be occluded.'));
        }
        return;
    }
    const skeleton = draftSkeleton(draft.label);
    const total = skeleton?.points.length ?? 0;
    const current = Math.min(placingIndex + 1, total || kps.length);
    const name = skeleton ? keypointName(skeleton, Math.min(placingIndex, total - 1)) : `point ${kps.length + 1}`;
    const counter = skeleton ? `${current} / ${total}` : `${kps.length} placed`;
    hint.replaceChildren(
        h('strong', {}, `Placing: ${name} (${counter}).`),
        keypointKeyHints(),
        h('span', { class: 'keypoints-hint__keys' }, 'Drag any point later; the box follows.'),
    );
    if (pendingOccluded) {
        hint.append(h('span', { class: 'keypoints-hint__pending' }, 'Next point will be occluded.'));
    }
}

function advance(): void {
    const kps = draftKeypoints();
    if (!kps) return;
    const skeleton = draftSkeleton(inHand.draft?.label ?? '');
    if (!skeleton) return;
    placingIndex += 1;
    if (placingIndex >= skeleton.points.length) {
        finishKeypoints(true);
        return;
    }
    selectPoint(placingIndex);
    refreshObjectPanel();
    updateKeypointsHint();
}

/** The pose being placed; the first click begins one. */
function poseInHand(): { draft: DraftAnnotation; keypoints: Keypoint[]; skeleton: Skeleton | null } {
    if (inHand.draft?.type === 'keypoints' && inHand.draft.keypoints) {
        return { draft: inHand.draft, keypoints: inHand.draft.keypoints, skeleton: draftSkeleton(inHand.draft.label) };
    }
    const label = draftLabel();
    const skeleton = draftSkeleton(label);
    const keypoints = (skeleton?.points ?? []).map((): Keypoint => [0, 0, 0]);
    const draft: DraftAnnotation = { type: 'keypoints', label, rotation: 0, isPreannotation: false, keypoints, points: [] };
    select(null);
    setDraft(draft);
    placingIndex = 0;
    justPlaced = false;
    lastPlaced = -1;
    placed = [];
    return { draft, keypoints, skeleton };
}

/** A click on the canvas with the keypoints tool in hand. */
export function keypointsClick(raw: Point): void {
    const point = clampToImageBounds(raw);
    const { draft, keypoints, skeleton } = poseInHand();
    // A point already placed (moved past with Tab) moves on to the next unplaced one.
    if (skeleton && keypoints[placingIndex]?.[2] > 0) placingIndex += 1;
    if (skeleton && placingIndex >= keypoints.length) {
        finishKeypoints(true);
        return;
    }
    // No template: each click adds the next point; finish with Enter or Tab.
    if (!skeleton) placingIndex = keypoints.length;
    keypoints[placingIndex] = [point.x, point.y, pendingOccluded ? 1 : 2];
    lastPlaced = placingIndex;
    placed.push(placingIndex);
    justPlaced = true;
    pendingOccluded = false;
    if (!skeleton) placingIndex = keypoints.length;
    updateKeypointsBox(draft);
    setDraft(draft);
    refreshObjectPanel();
    updateKeypointsHint();
    if (skeleton) advance();
}

/** Finish the pose being placed: commit it when it has a placed point. */
function finishKeypoints(commit = true): void {
    const draft = inHand.draft?.type === 'keypoints' ? inHand.draft : null;
    setDraft(null);
    placingIndex = 0;
    pendingOccluded = false;
    justPlaced = false;
    lastPlaced = -1;
    placed = [];
    selectPoint(-1);
    if (draft && commit && draft.keypoints && draft.keypoints.some(([, , v]) => v > 0) && pushToUndoStack()) {
        updateKeypointsBox(draft);
        addAnnotations(claim(draft));
        selectDrawn(draft);
        did('drawn');
    }
    refreshObjectPanel();
    updateKeypointsHint();
}

/** Take the point placed last back, to place it again; without another there is no pose. */
export function takeBackKeypoint(): void {
    const { draft } = inHand;
    const index = placed.pop();
    if (!draft?.keypoints || index === undefined || !placed.length) {
        resetKeypointsPlacement();
        refreshObjectPanel();
        return;
    }
    if (draftSkeleton(draft.label)) draft.keypoints[index] = [0, 0, 0];
    else draft.keypoints.length = index;
    goOnWith(draft, index);
}

/** Go on with a pose that was dropped, after its last point. */
export function resumePose(draft: DraftAnnotation): void {
    placed = (draft.keypoints ?? []).flatMap(([, , v], index) => (v > 0 ? [index] : []));
    goOnWith(draft, (placed.at(-1) ?? -1) + 1);
}

/** The point at `index` is the next to place. */
function goOnWith(draft: DraftAnnotation, index: number): void {
    placingIndex = index;
    lastPlaced = placed.at(-1) ?? -1;
    justPlaced = true;
    pendingOccluded = false;
    updateKeypointsBox(draft);
    setDraft(draft);
    selectPoint(index);
    refreshObjectPanel();
    updateKeypointsHint();
}

/** Make the point just placed occluded (or visible again); before one is placed, the next. */
export function toggleOccluded(): void {
    const last = draftKeypoints()?.[lastPlaced];
    if (justPlaced && last && inHand.draft) {
        last[2] = last[2] === 2 ? 1 : 2;
        updateKeypointsBox(inHand.draft);
        setDraft(inHand.draft);
        refreshObjectPanel();
    } else {
        pendingOccluded = !pendingOccluded;
    }
    updateKeypointsHint();
}

/** Leave the point being placed unlabelled and go to the next. */
export function skipKeypoint(): void {
    const kps = draftKeypoints();
    if (kps && draftSkeleton(inHand.draft?.label ?? '') && placingIndex < kps.length) kps[placingIndex] = [0, 0, 0];
    nextKeypoint();
}

/** Go to the next point as it is; without a template there is none, so the pose is finished. */
function nextKeypoint(): void {
    if (!draftKeypoints()) return;
    justPlaced = false;
    if (draftSkeleton(inHand.draft?.label ?? '')) advance();
    else finishKeypoints(true);
}

/** Tab and Enter while a pose is being placed. */
export const keypointsKeys: KeyLayer = (combo) => {
    if (!isPlacingKeypoints()) return false;
    if (combo === 'tab') nextKeypoint();
    else if (combo === 'enter' && draftKeypoints()) finishKeypoints(true);
    else return false;
    return true;
};
