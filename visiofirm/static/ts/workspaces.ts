/**
 * The Workspaces panel on the profile page.
 *
 * A single annotator never opens it: their personal workspace needs no
 * management. It exists so a team can create a shared workspace and invite
 * each other without reaching for the API.
 */

import { api } from './api.js';
import type { Member, Organisation, Role } from './types.js';

const ROLES: Role[] = ['owner', 'editor', 'viewer'];

function element(tag: string, className?: string, text?: string): HTMLElement {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
}

function roleSelect(current: Role, disabled: boolean): HTMLSelectElement {
    const select = document.createElement('select');
    select.className = 'ws-role';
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
    const row = element('li', 'ws-member');
    row.append(element('span', 'ws-member-name', member.username));
    row.append(element('span', 'ws-member-email', member.email));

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
        const remove = element('button', 'ws-remove', 'Remove');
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
    const card = element('section', 'ws-card');
    const head = element('header', 'ws-head');
    head.append(element('h3', 'ws-name', org.name));
    head.append(element('span', 'ws-badge', org.personal ? 'personal' : org.role));
    card.append(head);

    const members = element('ul', 'ws-members');
    for (const member of await api.orgs.members(org.slug)) {
        members.append(renderMember(org, member, reload));
    }
    card.append(members);

    if (!org.personal && org.role === 'owner') {
        const form = element('form', 'ws-invite') as HTMLFormElement;
        const input = document.createElement('input');
        input.placeholder = 'Username or email';
        input.required = true;
        const select = roleSelect('editor', false);
        const submit = element('button', 'ws-add', 'Add');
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
    container.textContent = 'Loading workspaces…';
    try {
        const orgs = await api.orgs.list();
        container.textContent = '';
        for (const org of orgs) container.append(await renderOrg(org, reload));
    } catch (error) {
        container.textContent = `Could not load workspaces: ${(error as Error).message}`;
        return;
    }

    const form = element('form', 'ws-create') as HTMLFormElement;
    const input = document.createElement('input');
    input.placeholder = 'New shared workspace name';
    input.required = true;
    const submit = element('button', 'ws-add', 'Create');
    (submit as HTMLButtonElement).type = 'submit';
    form.append(input, submit);
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        try {
            await api.orgs.create(input.value.trim());
            reload();
        } catch (error) {
            alert(`Could not create the workspace: ${(error as Error).message}`);
        }
    });
    container.append(form);
}
