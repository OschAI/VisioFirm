/** What the lists of the builder are made of: small icon buttons, a field's line and a weight. */
import { h } from '../../core/dom.js';
import type { AttributeDef } from '../../core/types.js';
import { attributeLabel, hotkeyOf } from '../../ui/fields/index.js';
import { FIELD_TYPE_LABELS } from '../../ui/fields/schema.js';
import { keyCaps } from '../../ui/keyboard/keyCaps.js';
import { defaultText } from './fieldDialog.js';

export function iconButton(icon: string, label: string, tip: string, run: () => void): HTMLButtonElement {
    return h('button', {
        type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', 'aria-label': label, 'data-tip': tip, 'data-tip-side': 'left', onclick: run,
    }, h('i', { class: `fas ${icon}`, 'aria-hidden': 'true' }));
}

/** A button with an icon and a word, of a class or a task. */
export function wordButton(icon: string, text: string, label: string, run: () => void, className = 'vf-btn vf-btn--sm vf-btn--ghost'): HTMLButtonElement {
    return h('button', { type: 'button', class: className, 'aria-label': label, onclick: run },
        h('i', { class: `fas ${icon}`, 'aria-hidden': 'true' }), text);
}

function summaryOf(defn: AttributeDef): string {
    return [
        defn.options?.join(', '),
        defn.required && 'required',
        defn.group,
        defn.default !== undefined && `default ${defaultText(defn.default)}`,
        defn.default_from,
        defn.show_if && `when ${defn.show_if.field} = ${String(defn.show_if.equals ?? defn.show_if.in)}`,
        defn.derive && `from ${defn.derive.task} (${defn.derive.mode})`,
    ].filter(Boolean).join(' · ');
}

/** A field's name and what it asks for; an item's own also says whether it is required and what it is for. */
export function fieldLine(defn: AttributeDef, own: boolean): HTMLElement[] {
    const summary = summaryOf(defn);
    return [
        h('span', { class: `vf-outline-badge${own ? '' : ' vf-outline-badge--sm'}` }, FIELD_TYPE_LABELS[defn.type] ?? defn.type),
        h('div', { class: 'vf-outline-main' },
            h('div', { class: 'vf-outline-title' },
                h('strong', {}, attributeLabel(defn.key)),
                h('code', { class: 'vf-outline-key' }, defn.key),
                own && defn.required && h('span', { class: 'vf-outline-pill vf-outline-pill--req' }, 'required'),
                defn.hotkey ? keyCaps(hotkeyOf(defn) ?? '') : null),
            summary ? h('span', { class: 'vf-outline-summary' }, summary) : null,
            own && defn.description ? h('span', { class: 'vf-outline-desc' }, defn.description) : null),
    ];
}

/** How much a field or a task counts for the agreement; 1 is what one without a weight has. */
export function weightInput(of: string, weight: number | undefined, set: (weight: number | undefined) => void): HTMLElement {
    const input = h('input', {
        type: 'text', class: 'vf-input vf-outline-weight__input', inputmode: 'decimal',
        value: String(weight ?? 1), 'aria-label': `Agreement weight for ${of}`,
    });
    input.addEventListener('change', () => {
        const value = Number(input.value);
        if (Number.isFinite(value) && value >= 0) set(value === 1 ? undefined : value);
        else input.value = String(weight ?? 1);
    });
    return h('label', { class: 'vf-outline-weight' }, 'Weight', input);
}
