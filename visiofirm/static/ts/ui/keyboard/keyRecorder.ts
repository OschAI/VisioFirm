/**
 * Ask for a key by having it pressed: what the person presses is shown as key
 * caps, saved with Enter or the button, and refused in place with the reason.
 *
 * Esc, Tab and Enter keep their meaning in the dialog, as they do in the
 * editors, so none of them can be picked.
 */
import { errorText, h } from '../../core/dom.js';
import { comboOf, keyParts } from '../../core/keys.js';
import { openDialog } from '../dialog.js';
import { keyCaps } from './keyCaps.js';

export interface KeyRecorderOptions {
    title: string;
    body: string;
    /** The key it has now. */
    current: string | null;
    /** Keep the key (null for none); throws what is wrong with it. */
    save(combo: string | null): Promise<void>;
    /** Another way out of a refusal: taking the key from what has it. */
    settle?(error: unknown, combo: string): { label: string; run(): Promise<void> } | null;
}

/** Record a key; true once one was saved. */
export async function recordKey(options: KeyRecorderOptions): Promise<boolean> {
    let combo = options.current;
    const shown = h('span', { class: 'vf-record__keys', 'aria-hidden': 'true' });
    const field = h('input', {
        type: 'text', class: 'vf-record__input', readonly: true, 'aria-label': 'Press the new key',
        'aria-describedby': 'vf-record-error',
    });
    const error = h('p', { class: 'vf-dialog__error', id: 'vf-record-error', role: 'alert' });
    const way = h('div', { class: 'vf-record__way' });
    const save = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary' }, 'Save');
    const none = h('button', { type: 'button', class: 'vf-btn vf-btn--ghost', disabled: !options.current }, 'No key');
    const dialog = h('dialog', { class: 'vf-dialog vf-dialog--info vf-record', 'aria-labelledby': 'vf-record-title' },
        h('form', { class: 'vf-dialog__form', method: 'dialog' },
            h('div', { class: 'vf-dialog__head' },
                h('span', { class: 'vf-dialog__ico', 'aria-hidden': 'true' }, h('i', { class: 'fas fa-keyboard' })),
                h('div', {}, h('h2', { id: 'vf-record-title' }, options.title), h('p', {}, options.body))),
            h('label', { class: 'vf-record__box' }, shown, field),
            error, way,
            h('div', { class: 'vf-dialog__acts' }, none, h('span', { class: 'vf-dialog__spacer' }),
                h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close('') }, 'Cancel'), save)));

    const render = (): void => {
        shown.replaceChildren(combo ? keyCaps(combo) : h('span', { class: 'ma-muted' }, 'Press a key\u2026'));
        field.value = combo ? keyParts(combo).join('+') : '';
        save.disabled = !combo || combo === options.current;
        error.textContent = '';
        way.replaceChildren();
    };
    const attempt = async (run: () => Promise<void>, tried: string | null): Promise<void> => {
        save.disabled = true;
        try {
            await run();
            dialog.close('ok');
        } catch (problem) {
            error.textContent = errorText(problem);
            const other = tried ? options.settle?.(problem, tried) : null;
            way.replaceChildren(...other ? [h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm', onclick: () => void attempt(() => other.run(), null),
            }, other.label)] : []);
            field.focus();
        }
    };

    field.addEventListener('keydown', (event) => {
        const pressed = comboOf(event);
        if (!pressed || /(^|\+)(tab|esc|enter)$/.test(pressed)) return;
        event.preventDefault();
        event.stopPropagation();
        combo = pressed;
        render();
    });
    none.addEventListener('click', () => void attempt(() => options.save(null), null));
    dialog.querySelector('form')?.addEventListener('submit', (event) => {
        event.preventDefault();
        const tried = combo;
        if (tried && !save.disabled) void attempt(() => options.save(tried), tried);
    });
    const closed = openDialog(dialog, field);
    render();
    return (await closed) === 'ok';
}
