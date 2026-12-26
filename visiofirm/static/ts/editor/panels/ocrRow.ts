/** One text line of the OCR panel: its number, its text to edit, and how sure the model was. */
import { h } from '../../core/dom.js';
import type { Annotation } from '../../core/types.js';
import { confidenceOf, textMetaOf } from '../ocrRegions.js';
import { inView } from '../state/image.js';
import { undoOnce } from '../tools/undoOnce.js';

/** A line the model was less sure of than this is to be looked at. */
export const LOW_CONFIDENCE = 0.8;

/** What a line asks of the list it is in. */
export interface LineActions {
    select(line: Annotation): void;
    /** Go to the line `delta` places on, as displayed. */
    moveFocus(line: Annotation, delta: number): void;
    /** Move the line `delta` places in the reading order, and stay on it. */
    reorder(line: Annotation, delta: number): void;
}

/** The line's text; one undo step for all that is typed while it has the focus. */
function lineInput(annotation: Annotation, number: number, actions: LineActions): HTMLInputElement {
    const input = h('input', {
        type: 'text', class: 'vf-input ocr-input', value: annotation.text ?? '',
        'aria-label': `Text of line ${number}`, spellcheck: 'false', autocomplete: 'off', readonly: inView.readOnly,
    });
    let keepForUndo = undoOnce();
    input.addEventListener('focus', () => { keepForUndo = undoOnce(); actions.select(annotation); });
    input.addEventListener('input', () => {
        if (keepForUndo()) annotation.text = input.value;
    });
    input.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') {
            event.preventDefault();
            actions.moveFocus(annotation, event.shiftKey ? -1 : 1);
        } else if (!inView.readOnly && event.altKey && (event.key === 'ArrowUp' || event.key === 'ArrowDown') && !event.ctrlKey && !event.metaKey) {
            event.preventDefault();
            event.stopPropagation();
            actions.reorder(annotation, event.key === 'ArrowUp' ? -1 : 1);
        } else if (event.key === 'Escape') {
            input.blur();
        }
    });
    return input;
}

export function lineRow(annotation: Annotation, number: number, actions: LineActions): HTMLElement {
    const meta = textMetaOf(annotation);
    const confidence = confidenceOf(annotation);
    const input = lineInput(annotation, number, actions);
    const metaLine = h('div', { class: 'ocr-line__meta' },
        h('span', { class: 'ocr-label' }, annotation.label || 'text'),
        h('span', {}, meta.language),
        h('span', {}, meta.script),
        meta.legibility !== 'legible' ? h('span', { class: 'ocr-warn' }, meta.legibility) : null);

    const accepted = !annotation.isPreannotation;
    const low = !accepted && confidence !== null && confidence < LOW_CONFIDENCE;
    const confidenceCell = h('span', { class: `ocr-conf${low ? ' ocr-conf--low' : ''}` },
        accepted
            ? h('i', { class: 'fas fa-check ocr-ok', 'aria-hidden': 'true' })
            : (confidence !== null ? confidence.toFixed(2) : '–'));
    const row = h('li', {
        class: `ocr-line${accepted ? '' : ' is-proposal'}${low ? ' is-low' : ''}`,
        'data-line': String(number),
    },
        h('button', {
            type: 'button', class: 'ocr-num', 'aria-label': `Select line ${number}`,
            onclick: () => actions.select(annotation),
        }, String(number)),
        h('div', { class: 'ocr-line__body' }, input, metaLine),
        confidenceCell);
    row.addEventListener('click', (event) => {
        if (event.target !== input) actions.select(annotation);
    });
    return row;
}
