/** A pose in the object pane: its joints with V/O/N toggles, mirror, and copy and paste of a pose. */
import { keypointName, mirrorKeypoints, updateKeypointsBox } from '../../core/annotypes/keypoints.js';
import { project } from '../../core/api/paths.js';
import { h, setPicked } from '../../core/dom.js';
import type { Annotation, Keypoint, Skeleton } from '../../core/types.js';
import { pushToUndoStack } from '../annotations.js';
import { inView } from '../state/image.js';
import { projectName } from '../state/page.js';
import { selectPoint, selection } from '../state/selection.js';
import { work } from '../state/task.js';

let poseClipboard: Keypoint[] | null = null;

const copyOf = (points: readonly Keypoint[]): Keypoint[] => points.map(([x, y, v]) => [x, y, v]);

/** How many joints a pose has, those its template names included, and how many are placed. */
export function countText(annotation: Annotation, skeleton: Skeleton | null): string {
    const points = annotation.keypoints ?? [];
    const total = Math.max(skeleton?.points.length ?? 0, points.length);
    return `${points.filter(([, , v]) => v > 0).length} / ${total} points`;
}

/** What the buttons over the joints do; `rerender` draws the pane again. */
function poseActions(annotation: Annotation, skeleton: Skeleton | null, draft: boolean, rerender: () => void): HTMLElement {
    const points = annotation.keypoints ?? [];
    // A pose is placed on the canvas first, and another person's is only looked at.
    const locked = draft || inView.readOnly;
    const canPaste = !locked && poseClipboard !== null && poseClipboard.length === points.length;
    const placed = points.some(([, , v]) => v > 0);
    const replace = (keypoints: Keypoint[]): void => {
        if (!pushToUndoStack()) return;
        annotation.keypoints = keypoints;
        updateKeypointsBox(annotation);
        rerender();
    };
    const action = (label: string, name: string, tip: string, icon: string, disabled: boolean, run: () => void): HTMLElement =>
        h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', disabled, 'data-tip': tip, 'aria-label': name, onclick: run,
        }, h('i', { class: icon, 'aria-hidden': 'true' }), label);
    return h('div', { class: 'ma-kp-actions' },
        action('Mirror', 'Mirror left and right', 'Mirror left and right', 'fas fa-arrows-left-right', locked,
               () => replace(mirrorKeypoints(annotation.keypoints ?? [], skeleton))),
        action('Copy pose', 'Copy pose', 'Copy this pose', 'far fa-copy', draft || !placed, () => {
            poseClipboard = copyOf(annotation.keypoints ?? []);
            rerender();
        }),
        action('Paste pose', 'Paste pose', 'Paste the copied pose onto this object', 'fas fa-paste', !canPaste, () => {
            if (poseClipboard) replace(copyOf(poseClipboard));
        }));
}

const STATES: ReadonlyArray<[0 | 1 | 2, string, string]> = [
    [2, 'V', 'visible'],
    [1, 'O', 'occluded'],
    [0, 'N', 'not labelled'],
];

/** One joint: its name, which picks it, and whether it is visible. */
function jointRow(annotation: Annotation, index: number, skeleton: Skeleton | null, draft: boolean, changed: () => void): HTMLElement {
    const point = annotation.keypoints?.[index] ?? [0, 0, 0];
    const name = keypointName(skeleton, index);
    const colour = skeleton?.points[index]?.color ?? skeleton?.colors?.[index] ?? work.colours[annotation.label] ?? '#64748b';
    const placing = draft && index === selection.point;
    const buttons = STATES.map(([value, letter, meaning]) => h('button', {
        type: 'button', class: 'ma-kp-btn', disabled: draft || inView.readOnly,
        'aria-label': `${name}: ${meaning}`, 'data-v': String(value),
        onclick: () => {
            if (!annotation.keypoints || !pushToUndoStack()) return;
            // Where it is now: it may have been dragged since this was drawn.
            const [x, y] = annotation.keypoints[index] ?? point;
            annotation.keypoints[index] = [x, y, value];
            updateKeypointsBox(annotation);
            show(value);
            changed();
        },
    }, letter));
    const show = (value: number): void => buttons.forEach((button, at) => setPicked(button, STATES[at][0] === value));
    show(point[2]);
    return h('li', { class: `ma-kp-row${placing ? ' is-placing' : ''}`, 'data-index': String(index) },
        h('span', { class: 'ma-kp-dot', 'aria-hidden': 'true', style: `background:${colour}` }),
        h('span', { class: 'ma-kp-name-wrap' },
            h('button', {
                type: 'button', class: 'ma-kp-name', disabled: draft, 'aria-label': `Select ${name}`,
                onclick: () => {
                    selectPoint(index);
                },
            }, name),
            placing ? h('span', { class: 'ma-kp-placing' }, 'placing') : null),
        h('span', { class: 'ma-kp-states', role: 'group', 'aria-label': `${name} visibility` }, ...buttons));
}

/** The pose's section of the object pane; `rerender` draws the pane again. */
export function renderPose(annotation: Annotation, skeleton: Skeleton | null, draft: boolean, rerender: () => void): HTMLElement {
    const total = Math.max(skeleton?.points.length ?? 0, annotation.keypoints?.length ?? 0);
    const count = h('span', { class: 'ma-object__meta' }, countText(annotation, skeleton));
    const recount = (): void => { count.textContent = countText(annotation, skeleton); };
    const template = skeleton
        ? h('p', { class: 'ma-object__template' },
            h('span', {}, `Template ${skeleton.name}`), ' · ',
            h('a', { href: `${project(projectName)}/settings#classes` }, 'edit in project settings'))
        : h('p', { class: 'ma-object__template ma-muted' }, 'No skeleton template for this class');
    return h('section', { class: 'ma-object__section' },
        h('div', { class: 'ma-object__section-head' }, h('h2', { class: 'ma-section-title' }, 'Keypoints'), count),
        template,
        poseActions(annotation, skeleton, draft, rerender),
        h('ol', { class: 'ma-kp-list' },
            ...Array.from({ length: total }, (_, index) => jointRow(annotation, index, skeleton, draft, recount))));
}
