/**
 * The workspaces under Settings > Workspaces; the server calls them organisations.
 *
 * A single annotator never opens it: their personal workspace needs no
 * management. It exists so a team can create a shared workspace, invite
 * each other -- an existing account by name, anyone else by email or with a
 * link -- and give it a logo, without reaching for the API.
 */

import { api } from '../core/api.js';
import { errorText, flashRetry, h } from '../core/dom.js';
import { workspaceEmblem } from '../ui/emblem.js';
import type { Invitation, Member, Organisation } from '../core/types.js';
import { busyButton, onSubmit, whileBusy } from '../ui/busy.js';
import { vfConfirm } from '../ui/dialog.js';
import { latest } from '../core/latest.js';
import { initSelects, refreshSelect } from '../ui/select.js';
import { notifyError } from '../ui/tray.js';
import { invitationLink, roleOf, roleSelect } from './inviting.js';

/** A button that does one thing at a time, and says what of it failed. */
function actionButton(text: string, look: string, failure: string, act: () => Promise<void>): HTMLButtonElement {
    return busyButton(text, `${look} vf-btn--sm`, act, (error) => { notifyError(failure, error); });
}

/** A form with one button, sent once however often that is pressed; what was typed stays when it fails. */
function actionForm(props: Record<string, string>, fields: HTMLElement[], text: string, act: () => Promise<void>, look = ''): HTMLFormElement {
    const form = h('form', props, ...fields, h('button', { type: 'submit', class: `${look}vf-btn vf-btn--primary vf-btn--sm` }, text));
    onSubmit(form, act);
    return form;
}

function renderMember(org: Organisation, member: Member, reload: () => void): HTMLElement {
    // An address means its owner, also where somebody else has it as a username.
    const named = member.username.includes('@') ? member.email : member.username;
    const row = h('li', { class: 'ws-member' });
    row.append(h('span', { class: 'ws-member-name' }, member.username));
    row.append(h('span', { class: 'ws-member-email' }, member.email));

    const readOnly = org.personal || org.role !== 'owner';
    const select = roleSelect(member.role, readOnly, `Role of ${member.username}`);
    select.addEventListener('change', async () => {
        try {
            await api.orgs.setMember(org.slug, named, roleOf(select));
            reload();
        } catch (error) {
            notifyError(`Could not change the role of ${member.username}`, error);
            select.value = member.role;
            refreshSelect(select);
        }
    });
    row.append(select);

    if (!readOnly) {
        const remove = actionButton('Remove', 'ws-remove vf-btn vf-btn--danger', `Could not remove ${member.username}`, async () => {
            const sure = await vfConfirm({
                title: `Remove ${member.username} from ${org.name}?`,
                body: 'They lose access to its projects at once.', confirm: 'Remove', danger: true,
            });
            if (!sure) return;
            await api.orgs.removeMember(org.slug, named);
            reload();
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

/** The invitations not yet taken up, in a list of their own: a new one is added without the rest of the page. */
function pendingInvitations(org: Organisation): { element: HTMLElement; refresh: () => Promise<void> } {
    const element = h('div', {});
    const row = (invitation: Invitation): HTMLElement => h('li', { class: 'ws-member ws-pending' },
        h('span', { class: 'ws-member-name' }, invitation.email ?? 'Invite link'),
        h('span', { class: 'ws-member-email' }, `${invitation.role} · until ${new Date(invitation.expires_at).toLocaleDateString()}`),
        actionButton('Cancel', 'ws-cancel vf-btn', 'Could not cancel the invitation', async () => {
            await api.orgs.cancelInvitation(org.slug, invitation.id);
            await refresh();
        }));
    const refreshes = latest();
    const refresh = async (): Promise<void> => {
        const isLatest = refreshes.begin();
        const pending = await api.orgs.invitations(org.slug);
        if (!isLatest()) return;
        element.replaceChildren(...(pending.length ? [
            h('h3', { class: 'ws-subhead' }, 'Pending invitations'),
            h('ul', { class: 'ws-members ws-pending-list' }, ...pending.map(row)),
        ] : []));
    };
    return { element, refresh };
}

/** Invite by email or make a link; an address that already has an account joins at once. */
function inviteForm(org: Organisation, reload: () => void, invited: () => Promise<void>): HTMLElement {
    const email = h('input', { type: 'email', class: 'vf-input', placeholder: 'Email (empty for a link anyone can use)', 'aria-label': 'Email to invite' });
    const role = roleSelect('editor', false, 'Role');
    const days = expiry(7);
    const result = h('div', { class: 'ws-invite-result', 'aria-live': 'polite' });
    const form = actionForm({ class: 'ws-invite-link', id: `${org.slug}-invite` }, [email, role, days], 'Invite', async () => {
        try {
            const made = await api.orgs.invite(org.slug, email.value.trim() || null, roleOf(role), Number(days.value));
            if (made.member) {
                reload();
                return;
            }
            result.replaceChildren(...invitationLink(made.link ?? '', made.invitation?.email ?? null));
            email.value = '';
        } catch (error) {
            result.replaceChildren(h('p', { class: 'vf-flash vf-flash-error' }, `Could not invite: ${errorText(error)}`));
            return;
        }
        await invited().catch((error: unknown) => { notifyError('Could not read the invitations again', error); });
    });
    form.append(result);
    return form;
}

function logoControls(org: Organisation, reload: () => void): HTMLElement {
    const input = h('input', { type: 'file', accept: 'image/*', hidden: true, 'aria-label': 'Logo image' });
    const upload = h('button', { type: 'button', class: 'vf-btn vf-btn--sm' }, org.logo_url ? 'Change logo' : 'Upload a logo');
    upload.addEventListener('click', () => input.click());
    input.addEventListener('change', () => {
        const file = input.files?.[0];
        // The same file can be picked again, after it failed.
        input.value = '';
        if (!file) return;
        void whileBusy(upload, () => api.orgs.setLogo(org.slug, file).then(reload, (error: unknown) => {
            notifyError('Could not set the logo', error);
        }));
    });
    return h('span', { class: 'ws-logo' }, input, upload, org.logo_url
        ? actionButton('Use the emblem', 'vf-btn', 'Could not remove the logo', () => api.orgs.removeLogo(org.slug).then(reload)) : null);
}

function addMemberForm(org: Organisation, reload: () => void): HTMLElement {
    const input = h('input', { class: 'vf-input', name: 'member', placeholder: 'Username or email', 'aria-label': 'Username or email', required: true });
    const role = roleSelect('editor', false, 'Role');
    return actionForm({ class: 'ws-invite' }, [input, role], 'Add', () =>
        api.orgs.setMember(org.slug, input.value.trim(), roleOf(role)).then(reload, (error: unknown) => {
            notifyError('Could not add the member', error);
        }), 'ws-add ');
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
        const pending = pendingInvitations(org);
        await pending.refresh();
        card.append(pending.element,
            h('h3', { class: 'ws-subhead' }, 'Add someone with an account'), addMemberForm(org, reload),
            h('h3', { class: 'ws-subhead' }, 'Invite someone new'), inviteForm(org, reload, pending.refresh));
    }
    return card;
}

/** Each change asks for the list again: only the last one asked for is shown. */
const lists = latest();

export async function mountWorkspaces(container: HTMLElement, username: string): Promise<void> {
    const reload = () => { void mountWorkspaces(container, username); };
    const isLatest = lists.begin();
    container.textContent = 'Loading workspaces…';
    try {
        // Put in place together, so that two reloads at once do not mix.
        const cards = await Promise.all((await api.orgs.list()).map((org) => renderOrg(org, username, reload)));
        if (!isLatest()) return;
        container.replaceChildren(...cards);
        initSelects(container);
        if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
    } catch (error) {
        if (!isLatest()) return;
        flashRetry(container, 'Could not load workspaces', error, reload);
        return;
    }

    const name = h('input', { class: 'vf-input', placeholder: 'New workspace name', 'aria-label': 'New workspace name', required: true });
    container.append(actionForm({ class: 'ws-create', id: 'create' }, [name], 'Create a workspace', () =>
        api.orgs.create(name.value.trim()).then(reload, (error: unknown) => {
            notifyError('Could not create the workspace', error);
        }), 'ws-add '));
}
