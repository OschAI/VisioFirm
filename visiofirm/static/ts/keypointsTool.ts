/**
 * Placing a keypoint pose on the canvas: click each joint in template order;
 * keys mark it occluded, skip it, go to the next point and finish.
 *
 * The draft lives in `currentAnnotation` until its last point is placed or
 * the person finishes it; then it becomes an annotation and is selected.
 */
import type { KeyLayer } from './actions.js';
import { updateKeypointsBox, keypointName } from './annotypes/keypoints.js';
import { clampToImageBounds, pushToUndoStack } from './annotationCore.js';
import { drawImage } from './annotationDrawing.js';
import { h } from './dom.js';
import { keypointKeyHints } from './keypointHints.js';
import {
    activeTask, annotations, claim, currentAnnotation, mode, selectedAnnotation, selectedClass,
    setCurrentAnnotation, setSelectedAnnotation, setSelectedPointIndex,
} from './globals.js';
import { refreshObjectPanel } from './objectPanel.js';
import type { DraftAnnotation, Keypoint, Point, Skeleton } from './types.js';

let placingIndex = 0;
let pendingOccluded = false;
let justPlaced = false;
let lastPlaced = -1;

const draftKeypoints = (): Keypoint[] | null => (
    currentAnnotation?.type === 'keypoints' ? (currentAnnotation.keypoints ?? null) : null
);

function draftSkeleton(label: string): Skeleton | null {
    const schema = activeTask?.class_schemas?.[label];
    return schema?.skeleton ?? null;
}

function draftLabel(): string {
    return selectedClass ?? activeTask?.classes[0] ?? '';
}

/** Start over: no point being placed. */
export function resetKeypointsPlacement(): void {
    placingIndex = 0;
    pendingOccluded = false;
    justPlaced = false;
    lastPlaced = -1;
    if (currentAnnotation?.type === 'keypoints') setCurrentAnnotation(null);
    updateKeypointsHint();
}

/** Whether the keypoints tool is placing a pose now. */
export function isPlacingKeypoints(): boolean {
    return mode === 'keypoints' || currentAnnotation?.type === 'keypoints';
}

/** Whether a pose has its first point, so the next one can be skipped. */
export const isPoseStarted = (): boolean => draftKeypoints() !== null;

/** The hint card over the canvas, updated for the point being placed. */
export function updateKeypointsHint(): void {
    const hint = document.getElementById('keypoints-hint');
    if (!hint) return;
    const draft = currentAnnotation?.type === 'keypoints' ? currentAnnotation : null;
    const placing = Boolean(draft) || (mode === 'keypoints' && !selectedAnnotation);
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
    const skeleton = draftSkeleton(currentAnnotation?.label ?? '');
    if (!skeleton) return;
    placingIndex += 1;
    if (placingIndex >= skeleton.points.length) {
        finishKeypoints(true);
        return;
    }
    setSelectedPointIndex(placingIndex);
    refreshObjectPanel();
    updateKeypointsHint();
    drawImage();
}

/** A click on the canvas with the keypoints tool in hand. */
export function keypointsClick(raw: Point): void {
    const point = clampToImageBounds(raw);
    const label = currentAnnotation?.type === 'keypoints' ? currentAnnotation.label : draftLabel();
    const skeleton = draftSkeleton(label);
    let draft: DraftAnnotation;
    if (currentAnnotation?.type === 'keypoints' && currentAnnotation.keypoints) {
        draft = currentAnnotation;
    } else {
        const initial: Keypoint[] = skeleton ? skeleton.points.map((): Keypoint => [0, 0, 0]) : [];
        draft = {
            type: 'keypoints', label, rotation: 0, isPreannotation: false,
            keypoints: initial, points: [],
        };
        setSelectedAnnotation(null);
        setCurrentAnnotation(draft);
        placingIndex = 0;
        justPlaced = false;
        lastPlaced = -1;
    }
    const kps = draft.keypoints as Keypoint[];
    if (skeleton) {
        // A point already placed (moved past with Tab) moves on to the next unplaced one.
        if (kps[placingIndex]?.[2] > 0) {
            placingIndex += 1;
            if (placingIndex >= kps.length) {
                finishKeypoints(true);
                return;
            }
        }
        const v: 1 | 2 = pendingOccluded ? 1 : 2;
        kps[placingIndex] = [point.x, point.y, v] as Keypoint;
        lastPlaced = placingIndex;
        justPlaced = true;
        pendingOccluded = false;
        updateKeypointsBox(draft);
        refreshObjectPanel();
        updateKeypointsHint();
        advance();
        return;
    }
    // No template: each click adds the next point; finish with Enter, Esc or Tab.
    if (pendingOccluded) kps.push([point.x, point.y, 1] as Keypoint);
    else kps.push([point.x, point.y, 2] as Keypoint);
    lastPlaced = kps.length - 1;
    justPlaced = true;
    pendingOccluded = false;
    placingIndex = kps.length;
    updateKeypointsBox(draft);
    refreshObjectPanel();
    updateKeypointsHint();
    drawImage();
}

/** Finish the pose being placed: commit it when it has a placed point. */
function finishKeypoints(commit = true): void {
    const draft = currentAnnotation?.type === 'keypoints' ? currentAnnotation : null;
    setCurrentAnnotation(null);
    placingIndex = 0;
    pendingOccluded = false;
    justPlaced = false;
    lastPlaced = -1;
    setSelectedPointIndex(-1);
    if (draft && commit && draft.keypoints && draft.keypoints.some(([, , v]) => v > 0) && pushToUndoStack()) {
        updateKeypointsBox(draft);
        annotations.push(claim(draft));
        setSelectedAnnotation(draft);
    }
    refreshObjectPanel();
    updateKeypointsHint();
    drawImage();
}

/** Make the point just placed occluded (or visible again); before one is placed, the next. */
export function toggleOccluded(): void {
    const last = draftKeypoints()?.[lastPlaced];
    if (justPlaced && last && currentAnnotation) {
        last[2] = last[2] === 2 ? 1 : 2;
        updateKeypointsBox(currentAnnotation);
        refreshObjectPanel();
        drawImage();
    } else {
        pendingOccluded = !pendingOccluded;
    }
    updateKeypointsHint();
}

/** Leave the point being placed unlabelled and go to the next. */
export function skipKeypoint(): void {
    const kps = draftKeypoints();
    if (kps && draftSkeleton(currentAnnotation?.label ?? '') && placingIndex < kps.length) kps[placingIndex] = [0, 0, 0];
    nextKeypoint();
}

/** Go to the next point as it is; without a template there is none, so the pose is finished. */
function nextKeypoint(): void {
    if (!draftKeypoints()) return;
    justPlaced = false;
    if (draftSkeleton(currentAnnotation?.label ?? '')) advance();
    else finishKeypoints(true);
}

/** Tab, Esc and Enter while a pose is being placed. */
export const keypointsKeys: KeyLayer = (combo) => {
    if (!isPlacingKeypoints()) return false;
    if (combo === 'tab') nextKeypoint();
    else if (combo === 'esc') finishKeypoints(true);
    else if (combo === 'enter' && draftKeypoints()) finishKeypoints(true);
    else return false;
    return true;
};
