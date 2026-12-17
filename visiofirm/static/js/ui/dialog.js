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
import { h } from '../dom.js';
import { uid } from './place.js';
import { keyCaps } from './keyCaps.js';
const SHOWN_ITEMS = 3;
const ICON = { info: 'fa-circle-info', warn: 'fa-triangle-exclamation', danger: 'fa-trash-can' };
function build(text, tone) {
    const titleId = uid('vf-dialog-title');
    const bodyId = uid('vf-dialog-body');
    const list = text.items?.length
        ? h('ul', { class: 'vf-dialog__list' }, ...text.items.slice(0, SHOWN_ITEMS).map((item) => h('li', {}, item)), text.items.length > SHOWN_ITEMS ? h('li', {}, `… and ${text.items.length - SHOWN_ITEMS} more`) : null)
        : null;
    const acts = h('div', { class: 'vf-dialog__acts' }, h('span', { class: 'vf-dialog__hint', 'aria-hidden': 'true' }, keyCaps('esc'), ' cancel'));
    const form = h('form', { class: 'vf-dialog__form', method: 'dialog' }, h('div', { class: 'vf-dialog__head' }, h('span', { class: 'vf-dialog__ico', 'aria-hidden': 'true' }, h('i', { class: `fas ${ICON[tone]}` })), h('div', {}, h('h2', { id: titleId }, text.title), text.body ? h('p', { id: bodyId }, text.body) : null)), list, acts);
    const dialog = h('dialog', {
        class: `vf-dialog vf-dialog--${tone}`,
        'aria-labelledby': titleId,
        'aria-describedby': text.body ? bodyId : false,
    }, form);
    // A click on the backdrop (the dialog itself, outside its form) cancels.
    dialog.addEventListener('click', (event) => { if (event.target === dialog)
        dialog.close(''); });
    return { dialog, form, acts };
}
/** Show `dialog` and settle with its return value once it closes (Esc gives ''); the focus goes back where it was. */
export function openDialog(dialog, focus) {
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
const answer = (label, kind) => h('button', { type: 'submit', class: `vf-btn ${kind}`, value: 'ok' }, label);
function dismiss(dialog, label = 'Cancel') {
    return h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close('') }, label);
}
/** Ask before doing something; resolves true when the person confirms. */
export async function vfConfirm(options) {
    const { dialog, acts } = build(options, options.danger ? 'danger' : 'info');
    const cancel = dismiss(dialog, options.cancel);
    const confirm = answer(options.confirm ?? 'OK', options.danger ? 'vf-btn--danger-solid' : 'vf-btn--primary');
    acts.append(cancel, confirm);
    return (await openDialog(dialog, options.danger ? cancel : confirm)) === 'ok';
}
/** Ask for one line of text; resolves to it, or null when cancelled. */
export async function vfPrompt(options) {
    const { dialog, form, acts } = build(options, 'info');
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
        if (problem)
            event.preventDefault();
    });
    const closed = openDialog(dialog, input);
    input.select();
    return (await closed) === 'ok' ? input.value.trim() : null;
}
/** Tell the person something that needs acknowledging. */
export async function vfAlert(options) {
    const { dialog, acts } = build(options, options.tone ?? 'info');
    const ok = answer('OK', 'vf-btn--primary');
    acts.append(ok);
    await openDialog(dialog, ok);
}
//# sourceMappingURL=dialog.js.map