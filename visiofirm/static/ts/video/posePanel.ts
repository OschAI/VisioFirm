/** What the side panel says of a selected pose: its joints, one by one, and what a track makes of them. */
import { keypointName, updateKeypointsBox } from '../core/annotypes/keypoints.js';
import type { PoseShape } from '../core/annotypes/shapes.js';
import { h } from '../core/dom.js';
import type { Keypoint } from '../core/types.js';
import { keyOfAction } from '../ui/keyboard/actions.js';
import { keyCaps } from '../ui/keyboard/keyCaps.js';
import { claim, edited, makeKeyframe, pushToUndoStack } from './edits.js';
import { sectionTitle } from './panelParts.js';
import { frameNumber, lastIndex } from './state/clip.js';
import { schemaOf, writable } from './state/page.js';
import { trackSelectedPose } from './tracking.js';

const STATES: ReadonlyArray<{ value: Keypoint[2]; letter: string; meaning: string }> = [
    { value: 2, letter: 'V', meaning: 'visible' }, { value: 1, letter: 'O', meaning: 'occluded' }, { value: 0, letter: 'N', meaning: 'not labelled' },
];

function setState(pose: PoseShape, index: number, value: Keypoint[2]): void {
    const [x, y, now] = pose.keypoints[index] ?? [0, 0, 0];
    if (now === value) return;
    pushToUndoStack();
    claim(pose);
    // A skeleton that has grown since: the joints between are there too, not labelled.
    while (pose.keypoints.length < index) pose.keypoints.push([0, 0, 0]);
    pose.keypoints[index] = [x, y, value];
    updateKeypointsBox(pose);
    edited();
}

function jointRow(pose: PoseShape, index: number, name: string): HTMLElement {
    const now = pose.keypoints[index]?.[2] ?? 0;
    return h('li', { class: 'ma-kp-row', 'data-index': String(index) },
        h('span', { class: 'ma-kp-name' }, name),
        h('span', { class: 'ma-kp-states', role: 'group', 'aria-label': `${name} visibility` }, ...STATES.map(({ value, letter, meaning }) =>
            h('button', {
                type: 'button', class: `ma-kp-btn${now === value ? ' is-active' : ''}`, 'aria-pressed': String(now === value),
                'aria-label': `${name}: ${meaning}`, 'data-v': String(value),
                disabled: !writable, onclick: () => setState(pose, index, value),
            }, letter))));
}

function counts({ isPreannotation }: PoseShape, placed: number, total: number): HTMLElement {
    const [keyframed, interpolated] = isPreannotation ? [0, placed] : [placed, 0];
    return h('p', { class: 'vv-object__counts' },
        h('strong', {}, String(keyframed)), ' keyframed, ',
        h('strong', {}, String(interpolated)), ' interpolated, ',
        h('strong', {}, String(total - placed)), ' not visible');
}

function actions({ isPreannotation }: PoseShape): HTMLElement {
    const key = keyOfAction('video.keyframe');
    return h('div', { class: 'vv-object__actions' },
        h('button', { type: 'button', class: 'vf-btn vf-btn--sm vf-btn--primary', onclick: () => void trackSelectedPose() },
            h('i', { class: 'fas fa-route', 'aria-hidden': 'true' }), ` Track points → ${frameNumber(lastIndex())}`),
        h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm', disabled: !isPreannotation,
            'data-tip': 'Make this frame a keyframe for the track', 'data-action': 'video.keyframe', onclick: makeKeyframe,
        }, 'Make keyframe ', key ? keyCaps(key) : null));
}

export function renderPose(pose: PoseShape): HTMLElement {
    const skeleton = schemaOf(pose.label)?.skeleton ?? null;
    const total = Math.max(skeleton?.points.length ?? 0, pose.keypoints.length);
    const placed = pose.keypoints.filter(([, , v]) => v > 0).length;
    return h('div', { class: 'vv-object__section' },
        sectionTitle('Keypoints on frame', `${placed} / ${total}`),
        counts(pose, placed, total),
        writable ? actions(pose) : null,
        writable ? h('p', { class: 'vv-object__note' },
            'Tracking follows each point with optical flow and snaps to the next keyframe, spreading the drift back '
            + '(as box tracking does today). Interpolation is linear per point; a point not visible in either '
            + 'keyframe stays not visible.') : null,
        h('details', { class: 'vv-joints' },
            h('summary', {}, `Joints (${total})`),
            h('ol', { class: 'ma-kp-list' }, ...Array.from({ length: total }, (_, index) => jointRow(pose, index, keypointName(skeleton, index))))));
}
