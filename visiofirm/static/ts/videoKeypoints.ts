/**
 * Placing a keypoint pose on a video frame: click each joint in template
 * order; keys mark it occluded, skip it, go to the next point and finish.
 */
import type { KeyLayer } from './actions.js';
import { keypointName, updateKeypointsBox } from './annotypes/keypoints.js';
import { h } from './dom.js';
import { keypointKeyHints } from './keypointHints.js';
import { globals, selectAnnotation, videoSchema } from './video_globals.js';
import { clampToImageBounds, toCanvasCoords } from './video_utils.js';
import type { Annotation, DraftAnnotation, Keypoint, Point, Skeleton } from './types.js';

export interface VideoKeypointHooks {
    draw(): void;
    /** The frame's annotations changed: mark dirty and refresh the timeline. */
    edited(): void;
    /** Push the frame onto its undo stack before committing. */
    snapshot(): void;
}

let hooks: VideoKeypointHooks | null = null;
let placingIndex = 0;
let pendingOccluded = false;
let justPlaced = false;
let lastPlaced = -1;

export function initVideoKeypoints(next: VideoKeypointHooks): void {
    hooks = next;
}

const draftKeypoints = (): Keypoint[] | null => (
    globals.currentAnnotation?.type === 'keypoints' ? (globals.currentAnnotation.keypoints ?? null) : null
);

function draftSkeleton(label: string): Skeleton | null {
    return videoSchema(label)?.skeleton ?? null;
}

function draftLabel(): string {
    return globals.selectedClass ?? globals.tasks[0]?.classes[0] ?? '';
}

export function resetVideoKeypoints(clearDraft = true): void {
    placingIndex = 0;
    pendingOccluded = false;
    justPlaced = false;
    lastPlaced = -1;
    if (clearDraft && globals.currentAnnotation?.type === 'keypoints') globals.currentAnnotation = null;
    updateVideoKeypointsHint();
}

export function isPlacingKeypoints(): boolean {
    return globals.currentAnnotation?.type === 'keypoints';
}

export function updateVideoKeypointsHint(): void {
    const hint = document.getElementById('keypoints-hint');
    if (!hint) return;
    const draft = globals.currentAnnotation?.type === 'keypoints' ? globals.currentAnnotation : null;
    const placing = Boolean(draft) || (globals.mode === 'keypoints' && !globals.selectedAnnotation);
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
            h('strong', {}, `Placing: ${first}${total}${label ? ` · ${label}` : ''}. Click the frame to place it.`),
        );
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
    const skeleton = draftSkeleton(globals.currentAnnotation?.label ?? '');
    if (!skeleton) return;
    placingIndex += 1;
    if (placingIndex >= skeleton.points.length) {
        finishKeypoints(true);
        return;
    }
    updateVideoKeypointsHint();
    hooks?.draw();
}

/** A click on the frame with the keypoints tool in hand. */
export function videoKeypointsClick(raw: Point): void {
    const point = clampToImageBounds(raw, globals.currentVideo);
    const label = globals.currentAnnotation?.type === 'keypoints' ? globals.currentAnnotation.label : draftLabel();
    const skeleton = draftSkeleton(label);
    let draft: DraftAnnotation;
    if (globals.currentAnnotation?.type === 'keypoints' && globals.currentAnnotation.keypoints) {
        draft = globals.currentAnnotation;
    } else {
        const initial: Keypoint[] = skeleton ? skeleton.points.map((): Keypoint => [0, 0, 0]) : [];
        draft = {
            type: 'keypoints', label, rotation: 0, isPreannotation: false,
            keypoints: initial, points: [],
        };
        selectAnnotation(null);
        globals.currentAnnotation = draft;
        placingIndex = 0;
        justPlaced = false;
        lastPlaced = -1;
    }
    const kps = draft.keypoints as Keypoint[];
    if (skeleton) {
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
        updateVideoKeypointsHint();
        advance();
        return;
    }
    if (pendingOccluded) kps.push([point.x, point.y, 1] as Keypoint);
    else kps.push([point.x, point.y, 2] as Keypoint);
    lastPlaced = kps.length - 1;
    justPlaced = true;
    pendingOccluded = false;
    placingIndex = kps.length;
    updateKeypointsBox(draft);
    updateVideoKeypointsHint();
    hooks?.draw();
}

/** Finish the pose being placed: commit it when it has a placed point. */
function finishKeypoints(commit = true): void {
    const draft = globals.currentAnnotation?.type === 'keypoints' ? globals.currentAnnotation : null;
    globals.currentAnnotation = null;
    placingIndex = 0;
    pendingOccluded = false;
    justPlaced = false;
    lastPlaced = -1;
    if (draft && commit && draft.keypoints && draft.keypoints.some(([, , v]) => v > 0)) {
        updateKeypointsBox(draft);
        hooks?.snapshot();
        globals.annotations.push(draft);
        selectAnnotation(draft as Annotation);
        hooks?.edited();
    }
    updateVideoKeypointsHint();
    hooks?.draw();
}

/** Make the point just placed occluded (or visible again); before one is placed, the next. */
export function toggleOccluded(): void {
    const last = draftKeypoints()?.[lastPlaced];
    if (justPlaced && last && globals.currentAnnotation) {
        last[2] = last[2] === 2 ? 1 : 2;
        updateKeypointsBox(globals.currentAnnotation);
        hooks?.draw();
    } else {
        pendingOccluded = !pendingOccluded;
    }
    updateVideoKeypointsHint();
}

/** Leave the point being placed unlabelled and go to the next. */
export function skipKeypoint(): void {
    const kps = draftKeypoints();
    if (kps && draftSkeleton(globals.currentAnnotation?.label ?? '') && placingIndex < kps.length) kps[placingIndex] = [0, 0, 0];
    nextKeypoint();
}

/** Go to the next point as it is; without a template there is none, so the pose is finished. */
function nextKeypoint(): void {
    justPlaced = false;
    if (draftSkeleton(globals.currentAnnotation?.label ?? '')) advance();
    else finishKeypoints(true);
}

/** Tab, Esc and Enter while a pose is being placed. */
export const videoKeypointsKeys: KeyLayer = (combo) => {
    if (!isPlacingKeypoints()) return false;
    if (combo === 'tab') nextKeypoint();
    else if (combo === 'esc' || combo === 'enter') finishKeypoints(true);
    else return false;
    return true;
};

/** The joint under a canvas point of the selected pose, or null. */
export function keypointHandleAt(annotation: Annotation, canvasX: number, canvasY: number): number | null {
    if (annotation.type !== 'keypoints' || !annotation.keypoints) return null;
    let closest = -1;
    let closestDistance = 20;
    annotation.keypoints.forEach(([x, y, v], index) => {
        if (v === 0) return;
        const p = toCanvasCoords(x, y, globals.viewport);
        const distance = Math.hypot(p.x - canvasX, p.y - canvasY);
        if (distance < closestDistance) {
            closest = index;
            closestDistance = distance;
        }
    });
    return closest >= 0 ? closest : null;
}
