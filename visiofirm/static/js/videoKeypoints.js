import { keypointName, updateKeypointsBox } from './annotypes/keypoints.js';
import { h } from './dom.js';
import { keypointKeyHints } from './keypointHints.js';
import { globals, selectAnnotation, videoSchema } from './video_globals.js';
import { clampToImageBounds, toCanvasCoords } from './video_utils.js';
let hooks = null;
let placingIndex = 0;
let pendingOccluded = false;
let justPlaced = false;
let lastPlaced = -1;
export function initVideoKeypoints(next) {
    hooks = next;
}
const draftKeypoints = () => (globals.currentAnnotation?.type === 'keypoints' ? (globals.currentAnnotation.keypoints ?? null) : null);
function draftSkeleton(label) {
    return videoSchema(label)?.skeleton ?? null;
}
function draftLabel() {
    return globals.selectedClass ?? globals.tasks[0]?.classes[0] ?? '';
}
export function resetVideoKeypoints(clearDraft = true) {
    placingIndex = 0;
    pendingOccluded = false;
    justPlaced = false;
    lastPlaced = -1;
    if (clearDraft && globals.currentAnnotation?.type === 'keypoints')
        globals.currentAnnotation = null;
    updateVideoKeypointsHint();
}
export function isPlacingKeypoints() {
    return globals.currentAnnotation?.type === 'keypoints';
}
export function updateVideoKeypointsHint() {
    const hint = document.getElementById('keypoints-hint');
    if (!hint)
        return;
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
        hint.replaceChildren(h('strong', {}, `Placing: ${first}${total}${label ? ` · ${label}` : ''}. Click the frame to place it.`));
        return;
    }
    const skeleton = draftSkeleton(draft.label);
    const total = skeleton?.points.length ?? 0;
    const current = Math.min(placingIndex + 1, total || kps.length);
    const name = skeleton ? keypointName(skeleton, Math.min(placingIndex, total - 1)) : `point ${kps.length + 1}`;
    const counter = skeleton ? `${current} / ${total}` : `${kps.length} placed`;
    hint.replaceChildren(h('strong', {}, `Placing: ${name} (${counter}).`), keypointKeyHints(), h('span', { class: 'keypoints-hint__keys' }, 'Drag any point later; the box follows.'));
    if (pendingOccluded) {
        hint.append(h('span', { class: 'keypoints-hint__pending' }, 'Next point will be occluded.'));
    }
}
function advance() {
    const kps = draftKeypoints();
    if (!kps)
        return;
    const skeleton = draftSkeleton(globals.currentAnnotation?.label ?? '');
    if (!skeleton)
        return;
    placingIndex += 1;
    if (placingIndex >= skeleton.points.length) {
        finishKeypoints(true);
        return;
    }
    updateVideoKeypointsHint();
    hooks?.draw();
}
/** A click on the frame with the keypoints tool in hand. */
export function videoKeypointsClick(raw) {
    const point = clampToImageBounds(raw, globals.currentVideo);
    const label = globals.currentAnnotation?.type === 'keypoints' ? globals.currentAnnotation.label : draftLabel();
    const skeleton = draftSkeleton(label);
    let draft;
    if (globals.currentAnnotation?.type === 'keypoints' && globals.currentAnnotation.keypoints) {
        draft = globals.currentAnnotation;
    }
    else {
        const initial = skeleton ? skeleton.points.map(() => [0, 0, 0]) : [];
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
    const kps = draft.keypoints;
    if (skeleton) {
        if (kps[placingIndex]?.[2] > 0) {
            placingIndex += 1;
            if (placingIndex >= kps.length) {
                finishKeypoints(true);
                return;
            }
        }
        const v = pendingOccluded ? 1 : 2;
        kps[placingIndex] = [point.x, point.y, v];
        lastPlaced = placingIndex;
        justPlaced = true;
        pendingOccluded = false;
        updateKeypointsBox(draft);
        updateVideoKeypointsHint();
        advance();
        return;
    }
    if (pendingOccluded)
        kps.push([point.x, point.y, 1]);
    else
        kps.push([point.x, point.y, 2]);
    lastPlaced = kps.length - 1;
    justPlaced = true;
    pendingOccluded = false;
    placingIndex = kps.length;
    updateKeypointsBox(draft);
    updateVideoKeypointsHint();
    hooks?.draw();
}
/** Finish the pose being placed: commit it when it has a placed point. */
function finishKeypoints(commit = true) {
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
        selectAnnotation(draft);
        hooks?.edited();
    }
    updateVideoKeypointsHint();
    hooks?.draw();
}
/** Make the point just placed occluded (or visible again); before one is placed, the next. */
export function toggleOccluded() {
    const last = draftKeypoints()?.[lastPlaced];
    if (justPlaced && last && globals.currentAnnotation) {
        last[2] = last[2] === 2 ? 1 : 2;
        updateKeypointsBox(globals.currentAnnotation);
        hooks?.draw();
    }
    else {
        pendingOccluded = !pendingOccluded;
    }
    updateVideoKeypointsHint();
}
/** Leave the point being placed unlabelled and go to the next. */
export function skipKeypoint() {
    const kps = draftKeypoints();
    if (kps && draftSkeleton(globals.currentAnnotation?.label ?? '') && placingIndex < kps.length)
        kps[placingIndex] = [0, 0, 0];
    nextKeypoint();
}
/** Go to the next point as it is; without a template there is none, so the pose is finished. */
function nextKeypoint() {
    justPlaced = false;
    if (draftSkeleton(globals.currentAnnotation?.label ?? ''))
        advance();
    else
        finishKeypoints(true);
}
/** Tab, Esc and Enter while a pose is being placed. */
export const videoKeypointsKeys = (combo) => {
    if (!isPlacingKeypoints())
        return false;
    if (combo === 'tab')
        nextKeypoint();
    else if (combo === 'esc' || combo === 'enter')
        finishKeypoints(true);
    else
        return false;
    return true;
};
/** The joint under a canvas point of the selected pose, or null. */
export function keypointHandleAt(annotation, canvasX, canvasY) {
    if (annotation.type !== 'keypoints' || !annotation.keypoints)
        return null;
    let closest = -1;
    let closestDistance = 20;
    annotation.keypoints.forEach(([x, y, v], index) => {
        if (v === 0)
            return;
        const p = toCanvasCoords(x, y, globals.viewport);
        const distance = Math.hypot(p.x - canvasX, p.y - canvasY);
        if (distance < closestDistance) {
            closest = index;
            closestDistance = distance;
        }
    });
    return closest >= 0 ? closest : null;
}
//# sourceMappingURL=videoKeypoints.js.map