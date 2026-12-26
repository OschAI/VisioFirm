/** Asks what stays where a person and somebody else changed the same thing, and names what has no place any more. */
import { copyText } from '../../core/clipboard.js';
import { errorText, h, setPicked } from '../../core/dom.js';
import { uid } from '../../core/place.js';
import { openDialog } from '../../ui/dialog.js';
import { merge, type Answers, type Difference, type Merged, type Rule, type Side } from './merge.js';

/** A value as a person can read it. */
function words(value: unknown): string {
    if (value === undefined || value === null) return 'Not there';
    if (typeof value === 'boolean') return value ? 'Yes' : 'No';
    return typeof value === 'object' ? JSON.stringify(value, (_key, one: unknown) => one ?? undefined, 1) : String(value);
}

/** One question: two buttons, neither of them picked. */
function question({ id, where, mine, theirs }: Difference, answered: (id: string, side: Side) => void): HTMLElement {
    const option = (side: Side, label: string, value: unknown): HTMLButtonElement => h('button', {
        type: 'button', class: 'vf-strategy', 'data-side': side, 'aria-pressed': 'false',
        onclick: () => {
            for (const button of options) setPicked(button, button.dataset.side === side);
            answered(id, side);
        },
    }, h('strong', {}, label), h('span', {}, words(value)));
    const options = [option('mine', 'Yours', mine), option('theirs', 'Stored now', theirs)];
    const title = uid('vf-merge-where');
    return h('div', { class: 'vf-merge__one', role: 'group', 'aria-labelledby': title },
        h('p', { id: title }, where), h('div', { class: 'vf-impact-strategies' }, ...options));
}

/** Something that fell away, with its text to copy. */
function gone({ where, mine, theirs }: Difference): HTMLElement {
    if (mine === undefined) {
        return h('div', { class: 'vf-merge__one', 'data-gone': where }, h('p', {}, where),
            `You deleted it. It may have another name by now, which stays: ${String(theirs)}.`);
    }
    const text = h('textarea', { class: 'vf-input vf-mono', rows: '5', readonly: true, 'aria-label': `Your ${where}` }, JSON.stringify(mine, null, 2));
    const copy = h('button', {
        type: 'button', class: 'vf-btn vf-btn--sm',
        onclick: () => void copyText(text.value).then(() => 'Copied', errorText).then((said) => { copy.textContent = said; }),
    }, 'Copy');
    return h('div', { class: 'vf-merge__one', 'data-gone': where }, h('p', {}, where), text, copy);
}

/** Ask what is open; null when it is left without an answer to each question. */
export async function askMerge({ asked, lost }: Pick<Merged<unknown>, 'asked' | 'lost'>): Promise<Answers | null> {
    const answers = new Map<string, Side>(lost.map(({ id }) => [id, 'theirs']));
    const titleId = uid('vf-merge-title');
    const confirm = h('button', { type: 'submit', value: 'ok', class: 'vf-btn vf-btn--primary', disabled: asked.length > 0 }, 'Continue');
    const answered = (id: string, side: Side): void => {
        answers.set(id, side);
        confirm.disabled = !asked.every((one) => answers.has(one.id));
    };
    const cancel = h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close('') }, 'Cancel');
    const dialog = h('dialog', { class: 'vf-dialog vf-sdialog vf-merge-dialog', 'aria-labelledby': titleId },
        h('form', { class: 'vf-sdialog__form', method: 'dialog' },
            h('div', { class: 'vf-dialog__head' }, h('div', {},
                h('h2', { id: titleId }, 'Changed meanwhile'),
                h('p', {}, 'Everything else that you changed is kept.'))),
            asked.length ? h('section', {}, h('h3', {}, 'What stays?'), ...asked.map((one) => question(one, answered))) : null,
            lost.length ? h('section', {},
                h('h3', {}, 'No longer has a place'),
                h('p', { class: 'vf-hint' }, 'It was renamed or deleted meanwhile. Copy what you still need of your changes.'),
                ...lost.map(gone)) : null,
            h('div', { class: 'vf-modal-actions' }, cancel, confirm)));
    return await openDialog(dialog, cancel) === 'ok' ? answers : null;
}

/** What two people made of `read`, together; null when a question about it is left. */
export async function mergeOrAsk<T>(rule: Rule<T>, read: T, mine: T, theirs: T): Promise<T | null> {
    const open = merge(rule, read, mine, theirs);
    if (!open.asked.length && !open.lost.length) return open.value;
    const answers = await askMerge(open);
    return answers && merge(rule, read, mine, theirs, answers).value;
}
