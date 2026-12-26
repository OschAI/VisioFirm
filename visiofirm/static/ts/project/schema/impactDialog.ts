/** What a change of the schema does to work already done, and how that work is handled. */
import { h, setPicked } from '../../core/dom.js';
import { uid } from '../../core/place.js';
import type { SchemaImpact } from '../../core/types.js';
import { openDialog } from '../../ui/dialog.js';

export type Strategy = 'archive' | 'map';

/** Ask how to go on; null when it is left. */
export async function askImpact(impact: readonly SchemaImpact[], message: string): Promise<Strategy | null> {
    let choice: Strategy = 'archive';
    const titleId = uid('vf-impact-title');
    const confirm = h('button', { type: 'submit', value: 'ok', class: 'vf-btn vf-btn--primary' }, 'Apply with archive');
    const option = (strategy: Strategy, label: string, what: string): HTMLButtonElement => h('button', {
        type: 'button', class: `vf-strategy${strategy === choice ? ' is-active' : ''}`, 'data-strategy': strategy,
        'aria-pressed': String(strategy === choice), onclick: () => pick(strategy),
    }, h('strong', {}, label), h('span', {}, what));
    const options = [
        option('archive', 'Archive', 'Keep old values and archive removed or retyped tasks. Nothing is deleted now.'),
        option('map', 'Map', 'Drop or reconcile values that no longer fit the new schema, and remove data of removed tasks and classes.'),
    ];
    function pick(strategy: Strategy): void {
        choice = strategy;
        for (const button of options) setPicked(button, button.dataset.strategy === choice);
        confirm.textContent = `Apply with ${choice}`;
    }
    const dialog = h('dialog', { class: 'vf-dialog vf-sdialog vf-impact-dialog', 'aria-labelledby': titleId },
        h('form', { class: 'vf-sdialog__form', method: 'dialog' },
            h('div', { class: 'vf-dialog__head' }, h('div', {},
                h('h2', { id: titleId }, 'Preview destructive changes'),
                h('p', {}, message))),
            h('ul', { class: 'vf-impact-list' }, ...impact.map((item) => h('li', { 'data-kind': item.kind },
                h('strong', {}, item.kind.replace(/_/g, ' ')),
                ' · ', item.message,
                h('span', { class: 'vf-impact-count' }, `${item.affected} affected`)))),
            h('p', { class: 'vf-hint' }, 'Choose how the existing data is handled:'),
            h('div', { class: 'vf-impact-strategies' }, ...options),
            h('div', { class: 'vf-modal-actions' },
                h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close('') }, 'Cancel'), confirm)));
    dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(''); });
    return await openDialog(dialog, options[0]) === 'ok' ? choice : null;
}
