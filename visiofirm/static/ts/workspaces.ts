/**
 * The organisations panel under Settings > Organisations.
 *
 * A single annotator never opens it: their personal workspace needs no
 * management. It exists so a team can create a shared workspace, invite
 * each other -- an existing account by name, anyone else by email or with a
 * link -- and give it a logo, without reaching for the API.
 */

import { api } from './api.js';
import { errorText, h } from './dom.js';
import { workspaceEmblem } from './emblem.js';
import type { Invitation, Member, Organisation, Role } from './types.js';
import { vfConfirm } from './ui/dialog.js';
import { initSelects, refreshSelect } from './ui/select.js';
import { notifyError } from './ui/tray.js';

const ROLES: Role[] = ['owner', 'editor', 'viewer'];

function roleSelect(current: Role, disabled: boolean, label: string): HTMLSelectElement {
    return h('select', { class: 'ws-role vf-select', 'data-size': 'sm', 'aria-label': label, disabled },
        ...ROLES.map((role) => new Option(role, role, false, role === current)));
}

function renderMember(org: Organisation, member: Member, reload: () => void): HTMLElement {
    const row = h('li', { class: 'ws-member' });
    row.append(h('span', { class: 'ws-member-name' }, member.username));
    row.append(h('span', { class: 'ws-member-email' }, member.email));

    const readOnly = org.personal || org.role !== 'owner';
    const select = roleSelect(member.role, readOnly, `Role of ${member.username}`);
    select.addEventListener('change', async () => {
        try {
            await api.orgs.setMember(org.slug, member.username, select.value as Role);
            reload();
        } catch (error) {
            notifyError(`Could not change the role of ${member.username}`, error);
            select.value = member.role;
            refreshSelect(select);
        }
    });
    row.append(select);

    if (!readOnly) {
        const remove = h('button', { class: 'ws-remove vf-btn vf-btn--danger vf-btn--sm' }, 'Remove');
        remove.addEventListener('click', async () => {
            const sure = await vfConfirm({
                title: `Remove ${member.username} from ${org.name}?`,
                body: 'They lose access to its projects at once.', confirm: 'Remove', danger: true,
            });
            if (!sure) return;
            try {
                await api.orgs.removeMember(org.slug, member.username);
                reload();
            } catch (error) {
                notifyError(`Could not remove ${member.username}`, error);
            }
        });
        row.append(remove);
    }
    return row;
}

function expiry(days: number): HTMLSelectElement {
    return h('select', { class: 'ws-expiry vf-select', 'data-size': 'sm', 'aria-label': 'Expires after' },
        ...([[1, '1 day'], [7, '7 days'], [30, '30 days'], [90, '90 days']] as const)
            .map(([value, text]) => new Option(text, String(value), false, value === days)));
}

function renderInvitation(org: Organisation, invitation: Invitation, reload: () => void): HTMLElement {
    const until = new Date(invitation.expires_at).toLocaleDateString();
    const cancel = h('button', { type: 'button', class: 'ws-cancel vf-btn vf-btn--sm' }, 'Cancel');
    cancel.addEventListener('click', async () => {
        try {
            await api.orgs.cancelInvitation(org.slug, invitation.id);
            reload();
        } catch (error) {
            notifyError('Could not cancel the invitation', error);
        }
    });
    return h('li', { class: 'ws-member ws-pending' },
        h('span', { class: 'ws-member-name' }, invitation.email ?? 'Invite link'),
        h('span', { class: 'ws-member-email' }, `${invitation.role} · until ${until}`),
        cancel);
}

/** Invite by email or make a link; an address that already has an account joins at once. */
function inviteForm(org: Organisation, reload: () => void): HTMLElement {
    const form = h('form', { class: 'ws-invite-link', id: `${org.slug}-invite` });
    const email = h('input', { type: 'email', class: 'vf-input', placeholder: 'Email (empty for a link anyone can use)', 'aria-label': 'Email to invite' });
    const role = roleSelect('editor', false, 'Role');
    const days = expiry(7);
    const submit = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary vf-btn--sm' }, 'Invite');
    const result = h('div', { class: 'ws-invite-result', 'aria-live': 'polite' });
    form.append(email, role, days, submit, result);
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        try {
            const made = await api.orgs.invite(org.slug, email.value.trim() || null, role.value as Role, Number(days.value));
            if (made.member) {
                reload();
                return;
            }
            const link = h('input', { class: 'vf-input ws-link-field', readonly: true, value: made.link ?? '', 'aria-label': 'Invitation link' });
            const copy = h('button', { type: 'button', class: 'vf-btn vf-btn--sm' }, 'Copy');
            copy.addEventListener('click', () => {
                link.select();
                void navigator.clipboard.writeText(link.value).then(() => { copy.textContent = 'Copied'; });
            });
            result.replaceChildren(
                h('p', { class: 'vf-muted' }, made.invitation?.email
                    ? `Send this link to ${made.invitation.email}; it works for that address only. The app sends no email.`
                    : 'Anyone with this link can join until it expires. It is shown once.'),
                h('div', { class: 'ws-link-row' }, link, copy),
            );
            email.value = '';
        } catch (error) {
            result.replaceChildren(h('p', { class: 'vf-flash vf-flash-error' }, `Could not invite: ${errorText(error)}`));
        }
    });
    return form;
}

function logoControls(org: Organisation, reload: () => void): HTMLElement {
    const input = h('input', { type: 'file', accept: 'image/*', hidden: true, 'aria-label': 'Logo image' });
    const upload = h('button', { type: 'button', class: 'vf-btn vf-btn--sm' }, org.logo_url ? 'Change logo' : 'Upload a logo');
    upload.addEventListener('click', () => input.click());
    input.addEventListener('change', async () => {
        const file = input.files?.[0];
        if (!file) return;
        try {
            await api.orgs.setLogo(org.slug, file);
            reload();
        } catch (error) {
            notifyError('Could not set the logo', error);
        }
    });
    const controls = h('span', { class: 'ws-logo' }, input, upload);
    if (org.logo_url) {
        const remove = h('button', { type: 'button', class: 'vf-btn vf-btn--sm' }, 'Use the emblem');
        remove.addEventListener('click', async () => {
            await api.orgs.removeLogo(org.slug).then(reload, (error) => notifyError('Could not remove the logo', error));
        });
        controls.append(remove);
    }
    return controls;
}

async function renderOrg(org: Organisation, username: string, reload: () => void): Promise<HTMLElement> {
    const card = h('section', { class: 'ws-card vf-card' });
    card.id = org.slug;
    const owner = !org.personal && org.role === 'owner';
    const head = h('header', { class: 'ws-head' });
    head.append(workspaceEmblem(org, username));
    head.append(h('h2', { class: 'ws-name' }, org.personal ? 'Personal' : org.name));
    head.append(h('span', { class: 'ws-badge' }, org.personal ? 'personal' : org.role));
    if (owner) head.append(logoControls(org, reload));
    card.append(head);

    const members = h('ul', { class: 'ws-members' });
    for (const member of await api.orgs.members(org.slug)) {
        members.append(renderMember(org, member, reload));
    }
    card.append(members);

    if (owner) {
        const pending = await api.orgs.invitations(org.slug);
        if (pending.length) {
            card.append(h('h3', { class: 'ws-subhead' }, 'Pending invitations'));
            card.append(h('ul', { class: 'ws-members ws-pending-list' }, ...pending.map((i) => renderInvitation(org, i, reload))));
        }
        card.append(h('h3', { class: 'ws-subhead' }, 'Add someone with an account'));
        const form = h('form', { class: 'ws-invite' });
        const input = document.createElement('input');
        input.placeholder = 'Username or email';
        input.name = 'member';
        input.setAttribute('aria-label', 'Username or email');
        input.className = 'vf-input';
        input.required = true;
        const select = roleSelect('editor', false, 'Role');
        const submit = h('button', { class: 'ws-add vf-btn vf-btn--primary vf-btn--sm' }, 'Add');
        (submit as HTMLButtonElement).type = 'submit';
        form.append(input, select, submit);
        form.addEventListener('submit', async (event) => {
            event.preventDefault();
            try {
                await api.orgs.setMember(org.slug, input.value.trim(), select.value as Role);
                reload();
            } catch (error) {
                notifyError('Could not add the member', error);
            }
        });
        card.append(form);
        card.append(h('h3', { class: 'ws-subhead' }, 'Invite someone new'));
        card.append(inviteForm(org, reload));
    }
    return card;
}

export async function mountWorkspaces(container: HTMLElement, username: string): Promise<void> {
    const reload = () => { void mountWorkspaces(container, username); };
    container.textContent = 'Loading organisations…';
    try {
        const orgs = await api.orgs.list();
        container.textContent = '';
        for (const org of orgs) container.append(await renderOrg(org, username, reload));
        initSelects(container);
        if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
    } catch (error) {
        container.replaceChildren(h('p', { class: 'vf-flash vf-flash-error' }, `Could not load organisations: ${(error as Error).message}`));
        return;
    }

    const form = h('form', { class: 'ws-create', id: 'create' });
    const input = document.createElement('input');
    input.placeholder = 'New organisation name';
    input.setAttribute('aria-label', 'New organisation name');
    input.className = 'vf-input';
    input.required = true;
    const submit = h('button', { class: 'ws-add vf-btn vf-btn--primary vf-btn--sm' }, 'Create an organisation');
    (submit as HTMLButtonElement).type = 'submit';
    form.append(input, submit);
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        try {
            await api.orgs.create(input.value.trim());
            reload();
        } catch (error) {
            notifyError('Could not create the organisation', error);
        }
    });
    container.append(form);
}
