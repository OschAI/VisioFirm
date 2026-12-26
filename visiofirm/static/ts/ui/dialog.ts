/**
 * VisioFirm's confirm, prompt and alert, in place of the browser's.
 *
 * Each is a promise over a native modal `<dialog>`: the browser keeps focus
 * inside it, makes the page behind inert and closes it on Escape, so this
 * only builds the content. A destructive confirm says what will be lost and
 * starts on Cancel.
 *
 *     if (await vfConfirm({ title: 'Delete 12 images?', danger: true, confirm: 'Delete 12 images',
 *                           body: 'Their annotations go too.', items: names })) { ... }
 */
import { h } from '../core/dom.js';
import { uid } from '../core/place.js';
import { enhanceSelect } from './select.js';
import { keyCaps } from './keyboard/keyCaps.js';

type Tone = 'info' | 'warn' | 'danger';

export interface DialogText {
    title: string;
    body?: string;
    /** What the action touches, listed: the first few, then "and N more". */
    items?: readonly string[];
}

export interface ConfirmOptions extends DialogText {
    confirm?: string;
    cancel?: string;
    danger?: boolean;
}

export interface PromptOptions extends DialogText {
    label: string;
    value?: string;
    placeholder?: string;
    confirm?: string;
    /** Why the value cannot be used, or null when it can. */
    validate?: (value: string) => string | null;
}

export interface Choice {
    value: string;
    text: string;
    /** Why it cannot be picked. */
    why?: string;
}

export interface ChooseOptions extends DialogText {
    label: string;
    /** The first that can be picked is, at first. */
    choices: readonly Choice[];
    confirm: string;
}

export interface AlertOptions extends DialogText {
    tone?: Tone;
}

const SHOWN_ITEMS = 3;
const ICON: Record<Tone, string> = { info: 'fa-circle-info', warn: 'fa-triangle-exclamation', danger: 'fa-trash-can' };

interface Built {
    dialog: HTMLDialogElement;
    form: HTMLFormElement;
    acts: HTMLElement;
}

/** A dialog with its title and text; the actions go into `acts`. */
export function buildDialog(text: DialogText, tone: Tone): Built {
    const titleId = uid('vf-dialog-title');
    const bodyId = uid('vf-dialog-body');
    const list = text.items?.length
        ? h('ul', { class: 'vf-dialog__list' },
            ...text.items.slice(0, SHOWN_ITEMS).map((item) => h('li', {}, item)),
            text.items.length > SHOWN_ITEMS ? h('li', {}, `… and ${text.items.length - SHOWN_ITEMS} more`) : null)
        : null;
    const acts = h('div', { class: 'vf-dialog__acts' },
        h('span', { class: 'vf-dialog__hint', 'aria-hidden': 'true' }, keyCaps('esc'), ' cancel'));
    const form = h('form', { class: 'vf-dialog__form', method: 'dialog' },
        h('div', { class: 'vf-dialog__head' },
            h('span', { class: 'vf-dialog__ico', 'aria-hidden': 'true' }, h('i', { class: `fas ${ICON[tone]}` })),
            h('div', {},
                h('h2', { id: titleId }, text.title),
                text.body ? h('p', { id: bodyId }, text.body) : null)),
        list,
        acts);
    const dialog = h('dialog', {
        class: `vf-dialog vf-dialog--${tone}`,
        'aria-labelledby': titleId,
        'aria-describedby': text.body ? bodyId : false,
    }, form);
    // A click on the backdrop (the dialog itself, outside its form) cancels.
    dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(''); });
    return { dialog, form, acts };
}

/** Show `dialog` and settle with its return value once it closes (Esc gives ''); the focus goes back where it was. */
export function openDialog(dialog: HTMLDialogElement, focus: HTMLElement): Promise<string> {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    document.body.append(dialog);
    dialog.showModal();
    focus.focus();
    return new Promise((resolve) => {
        dialog.addEventListener('close', () => {
            dialog.remove();
            opener?.focus();
            resolve(dialog.returnValue);
        }, { once: true });
    });
}

/** The action that answers: it submits the form, so Enter in a field picks it too. */
const answer = (label: string, kind: string): HTMLButtonElement =>
    h('button', { type: 'submit', class: `vf-btn ${kind}`, value: 'ok' }, label);

function dismiss(dialog: HTMLDialogElement, label = 'Cancel'): HTMLButtonElement {
    return h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close('') }, label);
}

/** Ask before doing something; resolves true when the person confirms. */
export async function vfConfirm(options: ConfirmOptions): Promise<boolean> {
    const { dialog, acts } = buildDialog(options, options.danger ? 'danger' : 'info');
    const cancel = dismiss(dialog, options.cancel);
    const confirm = answer(options.confirm ?? 'OK', options.danger ? 'vf-btn--danger-solid' : 'vf-btn--primary');
    acts.append(cancel, confirm);
    return (await openDialog(dialog, options.danger ? cancel : confirm)) === 'ok';
}

/** Ask for one line of text; resolves to it, or null when cancelled. */
export async function vfPrompt(options: PromptOptions): Promise<string | null> {
    const { dialog, form, acts } = buildDialog(options, 'info');
    const error = h('span', { class: 'vf-dialog__error', id: uid('vf-dialog-error'), role: 'alert' });
    const input = h('input', {
        class: 'vf-input', type: 'text', value: options.value ?? '', placeholder: options.placeholder ?? '',
        'aria-describedby': error.id,
    });
    acts.before(h('label', { class: 'vf-dialog__field' }, options.label, input, error));
    acts.append(dismiss(dialog), answer(options.confirm ?? 'OK', 'vf-btn--primary'));
    form.addEventListener('submit', (event) => {
        const problem = options.validate?.(input.value.trim()) ?? null;
        error.textContent = problem ?? '';
        input.setAttribute('aria-invalid', String(Boolean(problem)));
        if (problem) event.preventDefault();
    });
    const closed = openDialog(dialog, input);
    input.select();
    return (await closed) === 'ok' ? input.value.trim() : null;
}

/** Ask for one of several; resolves to its value, or null when cancelled. */
export async function vfChoose(options: ChooseOptions): Promise<string | null> {
    const { dialog, acts } = buildDialog(options, 'info');
    const select = h('select', { class: 'vf-select', 'aria-label': options.label }, ...options.choices.map(({ value, text, why }) => {
        const option = new Option(text, value);
        option.disabled = why !== undefined;
        if (why) option.dataset.reason = why;
        return option;
    }));
    select.value = options.choices.find(({ why }) => !why)?.value ?? '';
    const confirm = answer(options.confirm, 'vf-btn--primary');
    acts.before(h('div', { class: 'vf-dialog__field' }, options.label, select));
    acts.append(dismiss(dialog), confirm);
    enhanceSelect(select);
    return (await openDialog(dialog, dialog.querySelector<HTMLElement>('.vf-sel button') ?? confirm)) === 'ok' ? select.value : null;
}

/** Tell the person something that needs acknowledging. */
export async function vfAlert(options: AlertOptions): Promise<void> {
    const { dialog, acts } = buildDialog(options, options.tone ?? 'info');
    const ok = answer('OK', 'vf-btn--primary');
    acts.append(ok);
    await openDialog(dialog, ok);
}
