/** The dialogs of the schema editor: a form in rows that answers with what it reads, or says what is wrong. */
import { errorText, h, queryAll } from '../../core/dom.js';
import { uid } from '../../core/place.js';
import { openDialog } from '../../ui/dialog.js';
import { enhanceSelect } from '../../ui/select.js';
import { enhanceStepper } from '../../ui/stepper.js';

/** A value and the text it is shown as. */
export type Entry = readonly [value: string, text: string];

export function labelled(text: string, control: HTMLElement, hint?: string): HTMLElement {
    return h('div', { class: 'vf-sdialog__row' },
        h('span', { class: 'vf-sdialog__label' }, text),
        h('span', { class: 'vf-sdialog__control' }, control, hint ? h('span', { class: 'vf-hint' }, hint) : null));
}

export function selectField(label: string, entries: readonly Entry[], value: string): HTMLSelectElement {
    const select = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': label });
    for (const [entry, text] of entries) select.append(h('option', { value: entry }, text));
    select.value = entries.some(([entry]) => entry === value) ? value : '';
    return select;
}

export function textField(label: string, value: string, attributes: Record<string, string | boolean> = {}): HTMLInputElement {
    return h('input', { type: 'text', class: 'vf-input', value, 'aria-label': label, autocomplete: 'off', ...attributes });
}

export function numberField(label: string, value: number | null | undefined): HTMLInputElement {
    return h('input', {
        type: 'text', class: 'vf-input', 'data-stepper': 'sm', inputmode: 'decimal', value: String(value ?? ''), 'aria-label': label,
    });
}

export function checkbox(label: string, checked: boolean): HTMLInputElement {
    const box = h('input', { type: 'checkbox', class: 'vf-check', 'aria-label': label });
    box.checked = checked;
    return box;
}

export const checkRow = (label: string, box: HTMLInputElement): HTMLElement =>
    labelled(label, h('span', { class: 'vf-check-wrap' }, box));

/** Dress the selects and steppers of a form as the rest of the site has them. */
export function dress(root: ParentNode): void {
    queryAll<HTMLSelectElement>('select.vf-select', root).forEach((select) => enhanceSelect(select));
    queryAll<HTMLInputElement>('input[data-stepper]', root).forEach((input) => enhanceStepper(input));
}

export interface FormDialog<T> {
    title: string;
    intro: string;
    content: HTMLElement;
    submit: string;
    /** False when there is nothing to submit. */
    ready?: boolean;
    /** What has the focus first; without one, the first field. */
    focus?: HTMLElement;
    /** What the form says; throws what is wrong with it, which the dialog shows. */
    read(): T | Promise<T>;
}

/** Open a form; answers with what it reads, or undefined when it is left. */
export async function openForm<T>(config: FormDialog<T>): Promise<T | undefined> {
    const titleId = uid('vf-sdialog-title');
    const problem = h('p', { class: 'vf-flash vf-flash-error', role: 'alert', hidden: true });
    const submit = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary', disabled: config.ready === false }, config.submit);
    const dialog = h('dialog', { class: 'vf-dialog vf-sdialog', 'aria-labelledby': titleId });
    const form = h('form', { class: 'vf-sdialog__form' },
        h('div', { class: 'vf-dialog__head' }, h('div', {},
            h('h2', { id: titleId }, config.title),
            h('p', {}, config.intro))),
        config.content,
        problem,
        h('div', { class: 'vf-modal-actions' },
            h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close('') }, 'Cancel'), submit));
    dialog.append(form);
    dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(''); });
    let result: T | undefined;
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        problem.hidden = true;
        submit.disabled = true;
        try {
            // Read before closing, so that the dialog stays open on an error.
            const read = await config.read();
            // Left meanwhile: that is no answer.
            if (!dialog.open) return;
            result = read;
            dialog.close('ok');
        } catch (error) {
            problem.textContent = errorText(error);
            problem.hidden = false;
        } finally {
            submit.disabled = false;
        }
    });
    dress(dialog);
    const first = config.focus ?? form.querySelector<HTMLElement>('input, button') ?? submit;
    await openDialog(dialog, first);
    return result;
}
