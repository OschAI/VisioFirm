/** What the workspace page and the Share dialog show alike: a member's role to choose, and an invitation's link. */
import { h } from '../core/dom.js';
import type { Role } from '../core/types.js';
import { copyFor } from '../ui/copy.js';

const ROLES: Role[] = ['owner', 'editor', 'viewer'];
export const roleOf = ({ value }: HTMLSelectElement): Role => ROLES.find((role) => role === value) ?? 'viewer';

export function roleSelect(current: Role, disabled: boolean, label: string): HTMLSelectElement {
    return h('select', { class: 'ws-role vf-select', 'data-size': 'sm', 'aria-label': label, disabled },
        ...ROLES.map((role) => new Option(role, role, false, role === current)));
}

/** An invitation's link, shown once. */
export function invitationLink(value: string, email: string | null): HTMLElement[] {
    const link = h('input', { class: 'vf-input ws-link-field', readonly: true, value, 'aria-label': 'Invitation link' });
    const copy = h('button', { type: 'button', class: 'vf-btn vf-btn--sm', onclick: () => {
        link.select();
        void copyFor(value, () => { copy.textContent = 'Copied'; });
    } }, 'Copy');
    return [
        h('p', { class: 'vf-muted' }, email
            ? `Send this link to ${email}; it works for that address only. The app sends no email.`
            : 'Anyone with this link can join until it expires. It is shown once.'),
        h('div', { class: 'ws-link-row' }, link, copy),
    ];
}
