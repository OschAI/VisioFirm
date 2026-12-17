/**
 * The selected object's side-panel pane: its class attributes as a form and,
 * for a keypoints annotation, its joint list with V/O/N toggles, mirror and
 * copy-pose.
 */
import type { KeyLayer } from './actions.js';
import { keypointName, mirrorKeypoints, updateKeypointsBox } from './annotypes/keypoints.js';
import { pushToUndoStack } from './annotationCore.js';
import { drawImage } from './annotationDrawing.js';
import { attributesChanged } from './attributeMode.js';
import { h, requireId } from './dom.js';
import {
    annotations, classColors, currentAnnotation, onSelectionChange,
    ownTask, projectName, readOnly, schemaFor, selectedAnnotation, selectedPointIndex, setSelectedAnnotation,
    setSelectedPointIndex,
} from './globals.js';
import {
    hotkeyOf, missingRequiredAttributes, nextValue, renderAttributeForm, showIfMatches, type AttributeForm,
} from './fields/index.js';
import { showPane } from './sidePanel.js';
import { notify } from './ui/tray.js';
import type { Annotation, AttributeDef, ClassSchema, Keypoint } from './types.js';

let form: AttributeForm | null = null;
let poseClipboard: Keypoint[] | null = null;

const pane = (): HTMLElement | null => document.getElementById('pane-object');

function isDraft(annotation: Annotation): boolean {
    return annotation === currentAnnotation;
}

export function annotationNumber(annotation: Annotation): number | null {
    const peers = annotations.filter(
        (candidate) => !candidate.isPreannotation && candidate.label === annotation.label
            && ownTask(candidate) === ownTask(annotation),
    );
    const at = peers.indexOf(annotation);
    return at >= 0 ? at + 1 : null;
}

function schemaOf(annotation: Annotation): ClassSchema | undefined {
    return schemaFor(annotation);
}

function sectionTitle(text: string): HTMLElement {
    return h('h3', { class: 'ma-section-title' }, text);
}

function renderAttributes(annotation: Annotation, schema: ClassSchema, draft: boolean): HTMLElement {
    if (!annotation.attributes) annotation.attributes = {};
    const values = annotation.attributes;
    form = renderAttributeForm(schema.attributes, values, {
        disabled: readOnly,
        idPrefix: 'obj-attr',
        onChange: (key, value) => {
            // A pose being placed is not on the image yet.
            if (!draft && !pushToUndoStack()) return;
            if (!annotation.attributes) annotation.attributes = {};
            if (value === undefined) delete annotation.attributes[key];
            else annotation.attributes[key] = value;
            form?.setError(key, null);
            attributesChanged();
            drawImage();
        },
    });
    return h('section', { class: 'ma-object__section' }, sectionTitle('Attributes'), form.element);
}

function refreshKeypointRow(annotation: Annotation, index: number, buttons: HTMLButtonElement[],
                            count: HTMLElement, skeleton: ClassSchema['skeleton']): void {
    const point = annotation.keypoints?.[index] ?? [0, 0, 0];
    const states: Array<[0 | 1 | 2, number]> = [[2, 0], [1, 1], [0, 2]];
    buttons.forEach((button, at) => {
        const on = states[at][0] === point[2];
        button.classList.toggle('is-active', on);
        button.setAttribute('aria-pressed', String(on));
    });
    if (!isDraft(annotation)) updateKeypointsBox(annotation);
    const total = Math.max(skeleton?.points.length ?? 0, annotation.keypoints?.length ?? 0);
    count.textContent = `${annotation.keypoints?.filter(([, , v]) => v > 0).length ?? 0} / ${total} points`;
}

function renderKeypoints(annotation: Annotation, schema: ClassSchema | undefined, draft: boolean): HTMLElement {
    const skeleton = schema?.skeleton ?? null;
    const points = annotation.keypoints ?? [];
    const total = Math.max(skeleton?.points.length ?? 0, points.length);
    const placed = points.filter(([, , v]) => v > 0).length;
    const count = h('span', { class: 'ma-object__meta' }, `${placed} / ${total} points`);

    // A pose is placed on the canvas first, and another person's is only looked at.
    const locked = draft || readOnly;
    const canPaste = !locked && poseClipboard !== null && poseClipboard.length === points.length;
    const mirror = h('button', {
        type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', disabled: locked,
        'data-tip': 'Mirror left and right', 'aria-label': 'Mirror left and right',
        onclick: () => {
            if (!annotation.keypoints || draft || !pushToUndoStack()) return;
            annotation.keypoints = mirrorKeypoints(annotation.keypoints, skeleton);
            updateKeypointsBox(annotation);
            drawImage();
            renderObjectPanel();
        },
    }, h('i', { class: 'fas fa-arrows-left-right', 'aria-hidden': 'true' }), 'Mirror');
    const copy = h('button', {
        type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', disabled: draft || placed === 0,
        'data-tip': 'Copy this pose', 'aria-label': 'Copy pose',
        onclick: () => {
            if (!annotation.keypoints) return;
            poseClipboard = annotation.keypoints.map(([x, y, v]) => [x, y, v] as Keypoint);
            renderObjectPanel();
        },
    }, h('i', { class: 'far fa-copy', 'aria-hidden': 'true' }), 'Copy pose');
    const paste = h('button', {
        type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', disabled: !canPaste,
        'data-tip': 'Paste the copied pose onto this object', 'aria-label': 'Paste pose',
        onclick: () => {
            if (!annotation.keypoints || !poseClipboard || !pushToUndoStack()) return;
            annotation.keypoints = poseClipboard.map(([x, y, v]) => [x, y, v] as Keypoint);
            updateKeypointsBox(annotation);
            drawImage();
            renderObjectPanel();
        },
    }, h('i', { class: 'fas fa-paste', 'aria-hidden': 'true' }), 'Paste pose');

    const rows: HTMLElement[] = [];
    for (let index = 0; index < total; index++) {
        const point = points[index] ?? [0, 0, 0];
        const name = keypointName(skeleton, index);
        const colour = skeleton?.points[index]?.color ?? skeleton?.colors?.[index]
            ?? classColors[annotation.label] ?? '#64748b';
        const placing = draft && index === selectedPointIndex;
        const buttons: HTMLButtonElement[] = [];
        const states: Array<[0 | 1 | 2, string, string]> = [
            [2, 'V', 'visible'],
            [1, 'O', 'occluded'],
            [0, 'N', 'not labelled'],
        ];
        for (const [value, letter, meaning] of states) {
            const button = h('button', {
                type: 'button',
                class: 'ma-kp-btn',
                disabled: locked,
                'aria-pressed': String(point[2] === value),
                'aria-label': `${name}: ${meaning}`,
                'data-v': String(value),
                onclick: () => {
                    if (draft || !annotation.keypoints || !pushToUndoStack()) return;
                    annotation.keypoints[index] = [point[0], point[1], value] as Keypoint;
                    updateKeypointsBox(annotation);
                    refreshKeypointRow(annotation, index, buttons, count, skeleton);
                    drawImage();
                },
            }, letter);
            if (point[2] === value) button.classList.add('is-active');
            buttons.push(button);
        }
        rows.push(h('li', {
            class: `ma-kp-row${placing ? ' is-placing' : ''}`,
            'data-index': String(index),
        },
        h('span', { class: 'ma-kp-dot', 'aria-hidden': 'true', style: `background:${colour}` }),
        h('span', { class: 'ma-kp-name-wrap' },
            h('button', {
                type: 'button', class: 'ma-kp-name', disabled: draft,
                'aria-label': `Select ${name}`,
                onclick: () => {
                    if (draft || !annotation.keypoints) return;
                    setSelectedPointIndex(index);
                    drawImage();
                },
            }, name),
            placing ? h('span', { class: 'ma-kp-placing' }, 'placing') : null),
        h('span', { class: 'ma-kp-states', role: 'group', 'aria-label': `${name} visibility` }, ...buttons)));
    }

    const template = skeleton
        ? h('p', { class: 'ma-object__template' },
            h('span', {}, `Template ${skeleton.name}`), ' · ',
            h('a', { href: `/projects/${encodeURIComponent(projectName)}/settings#classes` }, 'edit in project settings'))
        : h('p', { class: 'ma-object__template ma-muted' }, 'No skeleton template for this class');

    return h('section', { class: 'ma-object__section' },
        h('div', { class: 'ma-object__section-head' }, sectionTitle('Keypoints'), count),
        template,
        h('div', { class: 'ma-kp-actions' }, mirror, copy, paste),
        h('ol', { class: 'ma-kp-list' }, ...rows));
}

/** Fill the object pane for the selected object (or the pose being placed). */
export function renderObjectPanel(): void {
    const host = pane();
    if (!host) return;
    const selected = selectedAnnotation ?? (currentAnnotation?.type === 'keypoints' ? currentAnnotation : null);
    form = null;
    if (!selected) {
        host.replaceChildren(h('p', { class: 'ma-muted ma-object__empty' },
            'Select an object to see its attributes.'));
        return;
    }
    const annotation = selected;
    const schema = schemaOf(annotation);
    const draft = isDraft(annotation);
    const number = draft ? null : annotationNumber(annotation);
    const total = Math.max(schema?.skeleton?.points.length ?? 0, annotation.keypoints?.length ?? 0);
    const placed = annotation.keypoints?.filter(([, , v]) => v > 0).length ?? 0;
    const colour = classColors[annotation.label] ?? '#64748b';

    const head = h('header', { class: 'ma-object__head' },
        h('span', { class: 'ma-object__dot', 'aria-hidden': 'true', style: `background:${colour}` }),
        h('div', { class: 'ma-object__title' },
            h('strong', {}, `${annotation.label}${number ? ` #${number}` : ''}`),
            annotation.type === 'keypoints'
                ? h('span', { class: 'ma-object__meta' }, `${placed} / ${total} points`) : null));

    const body: HTMLElement[] = [head];
    if (schema?.attributes?.length) body.push(renderAttributes(annotation, schema, draft));
    if (annotation.type === 'keypoints') body.push(renderKeypoints(annotation, schema, draft));
    host.replaceChildren(...body);
}

export function refreshObjectPanel(): void {
    renderObjectPanel();
}

/** The attributes to fill for an object, with their values now; those a `show_if` hides are left out. */
export function attributesOf(annotation: Annotation): Array<{ defn: AttributeDef; value: unknown }> {
    const defs = schemaOf(annotation)?.attributes ?? [];
    const value = (defn: AttributeDef): unknown => annotation.attributes?.[defn.key] ?? defn.default;
    const values = Object.fromEntries(defs.map((defn) => [defn.key, value(defn)]));
    return defs.filter((defn) => showIfMatches(defn, values)).map((defn) => ({ defn, value: values[defn.key] }));
}

/** Set an attribute from the keyboard: one undo step, and the form shows it with the focus where it was. */
export function setAttribute(annotation: Annotation, key: string, value: unknown): void {
    if (!pushToUndoStack()) return;
    annotation.attributes = { ...annotation.attributes, [key]: value };
    const focused = document.activeElement?.id;
    renderObjectPanel();
    if (focused) document.getElementById(focused)?.focus();
    drawImage();
}

/** Open the object's form on one attribute, to type its value. */
export function focusAttribute(key: string): void {
    showObjectPane();
    form?.focus(key);
}

/** An attribute's hotkey (Alt with a digit) on the selected object: a yes or no turns, a choice moves on. */
export const attributeKeys: KeyLayer = (combo) => {
    const annotation = selectedAnnotation;
    if (!annotation || isDraft(annotation)) return false;
    const found = attributesOf(annotation).find(({ defn }) => hotkeyOf(defn) === combo);
    const next = found && nextValue(found.defn, found.value);
    if (!found || next === undefined) return false;
    setAttribute(annotation, found.defn.key, next);
    return true;
};

/**
 * Refuse Approve when one of the objects leaves a required attribute empty.
 * Selects the first offending object, opens its attribute form and focuses
 * the field. True when the save must stop.
 */
export function blockApproveForMissingRequired(items: readonly Annotation[]): boolean {
    for (const annotation of items) {
        const schema = schemaOf(annotation);
        if (!schema?.attributes.length) continue;
        const missing = missingRequiredAttributes(schema.attributes, annotation.attributes);
        if (!missing.length) continue;
        setSelectedAnnotation(annotation);
        showPane('object');
        renderObjectPanel();
        const number = annotationNumber(annotation);
        const name = `${annotation.label}${number ? ` #${number}` : ''}`;
        for (const defn of missing) form?.setError(defn.key, 'Required');
        form?.focus(missing[0].key);
        notify({
            tone: 'error',
            title: 'Required attributes are missing',
            body: `${name}: fill in ${missing.map((defn) => defn.key).join(', ')} before approving.`,
        });
        drawImage();
        return true;
    }
    return false;
}

/** Show the pane and refresh it (used when selecting an object). */
export function showObjectPane(): void {
    showPane('object');
    renderObjectPanel();
}

export function initObjectPanel(): void {
    onSelectionChange((chosen) => {
        if (chosen) {
            const schema = schemaOf(chosen);
            if (schema?.attributes?.length || schema?.skeleton || chosen.type === 'keypoints') {
                const panel = requireId('side-panel');
                const shown = Array.from(panel.querySelectorAll<HTMLElement>('.ma-pane'))
                    .find((candidate) => !candidate.hidden)?.dataset.pane;
                // The history is read while working, and every step back selects something.
                if (shown !== 'object' && shown !== 'history') showPane('object', !panel.classList.contains('is-folded'));
            }
        }
        renderObjectPanel();
    });
    document.querySelector<HTMLElement>('.ma-rail-btn[data-pane="object"]')
        ?.addEventListener('click', renderObjectPanel);
    renderObjectPanel();
}
