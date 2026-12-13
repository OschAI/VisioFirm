/**
 * The organisations panel under Settings > Organisations.
 *
 * A single annotator never opens it: their personal workspace needs no
 * management. It exists so a team can create a shared workspace and invite
 * each other without reaching for the API.
 */

import { api } from './api.js';
import { h } from './dom.js';
import type { Member, Organisation, Role } from './types.js';

const ROLES: Role[] = ['owner', 'editor', 'viewer'];

function roleSelect(current: Role, disabled: boolean): HTMLSelectElement {
    const select = document.createElement('select');
    select.className = 'ws-role vf-input';
    select.disabled = disabled;
    for (const role of ROLES) {
        const option = document.createElement('option');
        option.value = role;
        option.textContent = role;
        option.selected = role === current;
        select.append(option);
    }
    return select;
}

function renderMember(org: Organisation, member: Member, reload: () => void): HTMLElement {
    const row = h('li', { class: 'ws-member' });
    row.append(h('span', { class: 'ws-member-name' }, member.username));
    row.append(h('span', { class: 'ws-member-email' }, member.email));

    const readOnly = org.personal || org.role !== 'owner';
    const select = roleSelect(member.role, readOnly);
    select.addEventListener('change', async () => {
        try {
            await api.orgs.setMember(org.slug, member.username, select.value as Role);
            reload();
        } catch (error) {
            alert(`Could not change the role: ${(error as Error).message}`);
            select.value = member.role;
        }
    });
    row.append(select);

    if (!readOnly) {
        const remove = h('button', { class: 'ws-remove vf-btn vf-btn--danger vf-btn--sm' }, 'Remove');
        remove.addEventListener('click', async () => {
            if (!confirm(`Remove ${member.username} from ${org.name}?`)) return;
            try {
                await api.orgs.removeMember(org.slug, member.username);
                reload();
            } catch (error) {
                alert(`Could not remove the member: ${(error as Error).message}`);
            }
        });
        row.append(remove);
    }
    return row;
}

async function renderOrg(org: Organisation, reload: () => void): Promise<HTMLElement> {
    const card = h('section', { class: 'ws-card vf-card' });
    card.id = org.slug;
    const head = h('header', { class: 'ws-head' });
    head.append(h('h3', { class: 'ws-name' }, org.name));
    head.append(h('span', { class: 'ws-badge' }, org.personal ? 'personal' : org.role));
    card.append(head);

    const members = h('ul', { class: 'ws-members' });
    for (const member of await api.orgs.members(org.slug)) {
        members.append(renderMember(org, member, reload));
    }
    card.append(members);

    if (!org.personal && org.role === 'owner') {
        const form = h('form', { class: 'ws-invite' });
        const input = document.createElement('input');
        input.placeholder = 'Username or email';
        input.className = 'vf-input';
        input.required = true;
        const select = roleSelect('editor', false);
        const submit = h('button', { class: 'ws-add vf-btn vf-btn--primary vf-btn--sm' }, 'Add');
        (submit as HTMLButtonElement).type = 'submit';
        form.append(input, select, submit);
        form.addEventListener('submit', async (event) => {
            event.preventDefault();
            try {
                await api.orgs.setMember(org.slug, input.value.trim(), select.value as Role);
                reload();
            } catch (error) {
                alert(`Could not add the member: ${(error as Error).message}`);
            }
        });
        card.append(form);
    }
    return card;
}

export async function mountWorkspaces(container: HTMLElement): Promise<void> {
    const reload = () => { void mountWorkspaces(container); };
    container.textContent = 'Loading organisations…';
    try {
        const orgs = await api.orgs.list();
        container.textContent = '';
        for (const org of orgs) container.append(await renderOrg(org, reload));
        if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
    } catch (error) {
        container.textContent = `Could not load organisations: ${(error as Error).message}`;
        return;
    }

    const form = h('form', { class: 'ws-create' });
    const input = document.createElement('input');
    input.placeholder = 'New organisation name';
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
            alert(`Could not create the organisation: ${(error as Error).message}`);
        }
    });
    container.append(form);
}
