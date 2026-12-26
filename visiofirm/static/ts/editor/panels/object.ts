/**
 * The side panel's object pane: the list of the image's objects
 * (objectList.ts), and under it the selected one's class attributes as a form
 * and, for a keypoints annotation, its joints (pose.ts).
 */
import type { KeyLayer } from '../../ui/keyboard/actions.js';
import { annotationTypeUI } from '../../core/annotypes/registry.js';
import { pushToUndoStack } from '../annotations.js';
import { attributesChanged } from '../shared/attributeMode.js';
import { h, requireId } from '../../core/dom.js';
import { inView } from '../state/image.js';
import { setMark } from '../state/objectMarks.js';
import { tasks } from '../state/page.js';
import { onSelectionChange, select, selection } from '../state/selection.js';
import { ownTask, schemaFor, work } from '../state/task.js';
import { inHand } from '../state/tool.js';
import {
    hotkeyOf, missingRequiredAttributes, nextValue, renderAttributeForm, showIfMatches, type AttributeForm,
} from '../../ui/fields/index.js';
import { createObjectList } from './objectList.js';
import { countText, renderPose } from './pose.js';
import { showPane } from './side.js';
import { notify } from '../../ui/tray.js';
import type { Annotation, AttributeDef, ClassSchema } from '../../core/types.js';

let form: AttributeForm | null = null;

/** Where the selected object is described, under the list. */
const details = h('div', { class: 'ma-object' });
/** A label map or a class for the whole image has no objects to list. */
const listsObjects = tasks.some((task) => {
    const type = annotationTypeUI(task.type);
    return !type.paints && !type.perItem;
});

function isDraft(annotation: Annotation): boolean {
    return annotation === inHand.draft;
}

export function annotationNumber(annotation: Annotation): number | null {
    const peers = inView.annotations.filter(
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
    return h('h2', { class: 'ma-section-title' }, text);
}

function renderAttributes(annotation: Annotation, schema: ClassSchema, draft: boolean): HTMLElement {
    if (!annotation.attributes) annotation.attributes = {};
    const values = annotation.attributes;
    form = renderAttributeForm(schema.attributes, values, {
        disabled: inView.readOnly,
        idPrefix: 'obj-attr',
        onChange: (key, value) => {
            // A pose being placed is not on the image yet.
            if (!draft && !pushToUndoStack()) return;
            if (!annotation.attributes) annotation.attributes = {};
            if (value === undefined) delete annotation.attributes[key];
            else annotation.attributes[key] = value;
            form?.setError(key, null);
            attributesChanged();
        },
    });
    return h('section', { class: 'ma-object__section' }, sectionTitle('Attributes'), form.element);
}

/** Fill the object pane for the selected object (or the pose being placed). */
export function renderObjectPanel(): void {
    const selected = selection.annotation ?? (inHand.draft?.type === 'keypoints' ? inHand.draft : null);
    form = null;
    if (!selected) {
        details.replaceChildren();
        return;
    }
    const annotation = selected;
    const schema = schemaOf(annotation);
    const draft = isDraft(annotation);
    const number = draft ? null : annotationNumber(annotation);
    const colour = work.colours[annotation.label] ?? '#64748b';

    const head = h('header', { class: 'ma-object__head' },
        h('span', { class: 'ma-object__dot', 'aria-hidden': 'true', style: `background:${colour}` }),
        h('div', { class: 'ma-object__title' },
            h('strong', {}, `${annotation.label}${number ? ` #${number}` : ''}`),
            annotation.type === 'keypoints'
                ? h('span', { class: 'ma-object__meta' }, countText(annotation, schema?.skeleton ?? null)) : null));

    // The list says which one is selected: only one with something to fill in is described.
    const body: HTMLElement[] = [head];
    if (schema?.attributes?.length) body.push(renderAttributes(annotation, schema, draft));
    if (annotation.type === 'keypoints') body.push(renderPose(annotation, schema?.skeleton ?? null, draft, renderObjectPanel));
    details.replaceChildren(...body.length > 1 ? body : []);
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
}

/** Open the object's form on one attribute, to type its value. */
export function focusAttribute(key: string): void {
    showObjectPane();
    form?.focus(key);
}

/** An attribute's hotkey (Alt with a digit) on the selected object: a yes or no turns, a choice moves on. */
export const attributeKeys: KeyLayer = (combo) => {
    const annotation = selection.annotation;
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
        setMark('locked', annotation, false);
        select(annotation);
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
    requireId('pane-object').replaceChildren(
        listsObjects ? createObjectList() : h('p', { class: 'ma-muted' }, 'This image is labelled with the classes below it, and has no objects to list.'), details);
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
