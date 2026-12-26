/** The parts of the panel that are written to while it is used. */
import { h } from '../core/dom.js';

export const view = {
    log: h('div', { class: 'vf-assistant-log', role: 'log', 'aria-live': 'polite' }),
    input: h('textarea', { class: 'vf-assistant-input', rows: '2' }),
    send: h('button', { class: 'vf-btn vf-btn--primary', type: 'button' }, 'Send'),
    stop: h('button', { class: 'vf-btn', type: 'button', hidden: true }, 'Stop'),
    status: h('span', { class: 'vf-assistant-status' }),
    tokens: h('span', { class: 'vf-assistant-tokens' }),
    attachment: h('div', { class: 'vf-assistant-attachment', hidden: true }),
};

/** A line of the panel's own in the conversation. */
export function note(text: string, kind: 'note' | 'error' = 'note'): void {
    view.log.append(h('div', { class: `vf-msg vf-msg-${kind}` }, text));
}

/** A round button with an icon, named by its tooltip. */
export function iconButton(label: string, icon: string, onclick: () => void): HTMLButtonElement {
    return h('button', { class: 'vf-icon-btn', type: 'button', 'data-tip': label, 'aria-label': label, onclick },
        h('i', { class: `fa-solid ${icon}`, 'aria-hidden': 'true' }));
}
