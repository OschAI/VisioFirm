/**
 * The class buttons above the canvas: one compact button per class of the
 * active task, filled with the class's colour so it can be matched to the
 * shapes at a glance, with its key and an eye that hides its shapes.
 */
import { ClassKeys } from '../core/classKeys.js';
import { inkOn, normalizeHex } from '../core/colour.js';
import { byId, h, queryAll, requireId } from '../core/dom.js';
import { keyCaps } from '../ui/keyboard/keyCaps.js';
import { showPicked } from '../ui/overflow.js';
import { setTip } from '../ui/tooltip.js';
import { pushToUndoStack } from './annotations.js';
import { refreshOcrPanel } from './panels/ocr.js';
import { revealPredictions, updateAnnotationSummary } from './predictionFilter.js';
import { bindLabelSearch, filterLabels } from './shared/labelSearch.js';
import { inView, setAnnotations } from './state/image.js';
import { tasks } from './state/page.js';
import { onSelectionChange, pickClass, select, selection, setImageClass } from './state/selection.js';
import { claim, ownTask, work } from './state/task.js';
import { isClassHidden, toggleClassHidden } from './state/visible.js';
import { refreshBoxFilters } from './views/viewer.js';

/** What picks each class of the active task. */
let classKeys = new ClassKeys([]);

/** The class a key press picks. */
export const classForKey = (combo: string): string | undefined => classKeys.classFor(combo);
export const keyOfClass = (name: string): string | undefined => classKeys.keyFor(name);

export const classTags = () => queryAll('#class-tags-container .class-tag');

/** Mark the class in hand (a classified image's label) and the selected object's, and keep it in view. */
export function updateClassTags(): void {
    const inHand = work.type.perItem ? selection.imageClass : selection.className;
    for (const tag of classTags()) {
        tag.classList.toggle('selected', tag.dataset.class === inHand);
        tag.classList.toggle('highlighted', tag.dataset.class === selection.annotation?.label);
    }
    showPicked(requireId('class-tags-container'));
}

/** Show or hide a class's shapes; hidden, one of them is no longer selected. */
function toggleClass(cls: string): void {
    if (toggleClassHidden(cls) && selection.annotation?.label === cls) select(null);
    renderClassTags();
    updateAnnotationSummary();
    refreshBoxFilters();
}

function classTag(cls: string, colour: string): HTMLElement {
    const combo = keyOfClass(cls);
    const hidden = isClassHidden(cls);
    const pick = h('button', { type: 'button', class: 'class-tag-label', onclick: () => chooseClass(cls) }, cls);
    setTip(pick, cls, combo);
    const eyeName = `${hidden ? 'Show' : 'Hide'} ${cls}`;
    const eye = h('button', { type: 'button', class: 'class-visibility-btn', 'aria-label': eyeName, onclick: () => toggleClass(cls) },
        h('i', { class: `fas ${hidden ? 'fa-eye-slash' : 'fa-eye'}`, 'aria-hidden': 'true' }));
    setTip(eye, eyeName);
    const tag = h('div', { class: `class-tag${hidden ? ' hidden-class-tag' : ''}`, 'data-class': cls },
        pick,
        combo ? keyCaps(combo, { hidden: true }) : null,
        // A classification has no shapes to hide.
        work.type.perItem ? null : eye);
    tag.style.setProperty('--class-colour', normalizeHex(colour));
    tag.style.setProperty('--class-ink', inkOn(colour));
    return tag;
}

const searchBox = (): HTMLInputElement => requireId<HTMLInputElement>('class-search-input');

/** Show the active task's classes, those the search box asks for. */
export function renderClassTags(): void {
    classKeys = new ClassKeys(Object.keys(work.colours), work.task.class_schemas);
    const title = byId('class-bar-task');
    if (title) title.textContent = tasks.length > 1 ? `${work.task.name ?? ''} classes` : '';
    requireId('class-tags-container').replaceChildren(
        ...Object.entries(work.colours).map(([cls, colour]) => classTag(cls, colour)));
    updateClassTags();
    filterLabels(searchBox(), classTags());
}

/** One label per image: picking it again takes it off. Other tasks keep theirs. */
function labelImage(cls: string): void {
    revealPredictions();
    if (!pushToUndoStack()) return;
    const label = selection.imageClass === cls ? null : cls;
    setImageClass(label);
    const others = inView.annotations.filter((a) => !ownTask(a));
    setAnnotations(label
        ? [...others, claim({ type: work.type.shape, label, rotation: 0, isPreannotation: false })]
        : others);
    updateClassTags();
}

/**
 * Pick a class: for the object that was picked, or for the next one drawn. One
 * just drawn keeps its class, and is let go of.
 */
export function chooseClass(cls: string): void {
    if (work.type.perItem) {
        labelImage(cls);
        return;
    }
    if (selection.annotation && !selection.justDrawn) {
        if (selection.annotation.label === cls || !pushToUndoStack()) return;
        selection.annotation.label = cls;
        // Selected again: what shows its class is told.
        select(selection.annotation);
        refreshOcrPanel();
        return;
    }
    if (selection.justDrawn) select(null);
    pickClass(cls);
    updateClassTags();
}

export function initClassBar(): void {
    renderClassTags();
    onSelectionChange(updateClassTags);
    bindLabelSearch(searchBox(), classTags, (tag) => { if (tag.dataset.class) chooseClass(tag.dataset.class); });
}
