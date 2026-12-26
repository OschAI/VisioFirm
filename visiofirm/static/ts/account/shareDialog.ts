/**
 * Who a project is shared with, and sharing it: any element with `data-share`
 * (the project's folder) and `data-title` opens this.
 *
 * A project is shared by its workspace. One in a personal workspace moves to a
 * shared one first, picked or made here; then people are invited into it. All of
 * it goes through the routes of the workspace page and the Danger zone, which
 * decide who may.
 */
import { api, call } from '../core/api.js';
import { project } from '../core/api/paths.js';
import { errorText, h, plural } from '../core/dom.js';
import type { Member, Organisation, Role } from '../core/types.js';
import { onSubmit, whileBusy } from '../ui/busy.js';
import { buildDialog, openDialog } from '../ui/dialog.js';
import { initSelects } from '../ui/select.js';
import { invitationLink, roleOf, roleSelect } from './inviting.js';

/** What a project's settings say of where it is; see visiofirm/schemas/projects.py. */
interface Place {
    org: string;
    org_name: string;
    personal: boolean;
    role: Role;
    visibility: 'organisation' | 'private';
}

const NEW = 'new';
/** How long a link made here works. */
const LINK_DAYS = 7;

const field = (label: string, control: HTMLElement): HTMLElement => h('label', { class: 'vf-dialog__field' }, label, control);

/** Somebody by their name or address, and their role: `add` answers with the link to pass on, or null when they joined at once. */
function peopleFields() {
    const who = h('input', { class: 'vf-input', name: 'who', placeholder: 'Username or email', 'aria-label': 'Username or email', autocomplete: 'off' });
    const role = roleSelect('editor', false, 'Role');
    const named = (): string => who.value.trim();
    return {
        element: h('div', { class: 'ws-invite' }, who, role),
        who,
        named,
        add: async (org: string, members: readonly Member[]): Promise<HTMLElement[]> => {
            const name = named();
            // Set again, their role would change without a word.
            const known = members.find(({ username, email }) => username === name || email.toLowerCase() === name.toLowerCase());
            if (known) throw new Error(`${known.username} is a member already, as ${known.role}.`);
            if (!name.includes('@')) {
                await api.orgs.setMember(org, name, roleOf(role));
                return [];
            }
            const made = await api.orgs.invite(org, name, roleOf(role), LINK_DAYS);
            return made.link ? invitationLink(made.link, name) : [];
        },
        link: async (org: string): Promise<HTMLElement[]> => {
            const made = await api.orgs.invite(org, null, roleOf(role), LINK_DAYS);
            return invitationLink(made.link ?? '', null);
        },
        clear: (): void => { who.value = ''; },
    };
}

/** Which workspace the project moves to: one the person owns, or a new one. */
function workspaceFields(orgs: Organisation[], title: string) {
    const name = h('input', { class: 'vf-input', name: 'workspace', required: true, value: `${title} team`, 'aria-label': 'Name of the new workspace' });
    const named = field('Name of the new workspace', name);
    const pick = h('select', { class: 'vf-select', 'aria-label': 'Workspace' },
        ...orgs.map((org) => new Option(`${org.name} · ${plural(org.members, 'member')}`, org.slug)), new Option('New workspace…', NEW));
    const show = (): void => { named.hidden = name.disabled = pick.value !== NEW; };
    pick.addEventListener('change', show);
    show();
    let made: Organisation | null = null;
    return {
        elements: [orgs.length ? field('Workspace', pick) : null, named],
        /** The slug of the workspace chosen; a new one is made once, also when what comes after it fails and is tried again. */
        choose: async (): Promise<string> => {
            if (pick.value !== NEW) return pick.value;
            const wanted = name.value.trim();
            if (made?.name !== wanted) made = await api.orgs.create(wanted);
            return made.slug;
        },
    };
}

const memberRow = ({ username, email, role }: Member): HTMLElement => h('li', { class: 'ws-member' },
    h('span', { class: 'ws-member-name' }, username), h('span', { class: 'ws-member-email' }, email), h('span', { class: 'ws-badge' }, role));

/** Ask who the project is for; the page is read again afterwards when the project moved. */
export async function openShareDialog(folder: string, title: string): Promise<void> {
    const readPlace = (): Promise<Place> => call<Place>('GET', `${project(folder)}/settings`);
    let place = await readPlace();
    const owned = place.personal ? (await api.orgs.list()).filter((org) => !org.personal && org.role === 'owner') : [];
    let members = place.personal ? [] : await api.orgs.members(place.org);
    let moved = false;

    const { dialog, form, acts } = buildDialog({ title: `Share ${title}` }, 'info');
    dialog.classList.add('ws-share');
    const content = h('div', { class: 'ws-share__body' });
    const said = h('div', { class: 'ws-invite-result', 'aria-live': 'polite' });
    const submit = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary' });
    const close = h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close('') });
    acts.before(content, said);
    acts.append(close, submit);
    const fail = (error: unknown): void => said.replaceChildren(h('p', { class: 'vf-flash vf-flash-error', role: 'alert' }, errorText(error)));

    const people = peopleFields();
    const workspace = workspaceFields(owned, title);
    const link = h('button', { type: 'button', class: 'vf-btn vf-btn--sm ws-share__link', onclick: () => void whileBusy(link, async () => {
        try {
            said.replaceChildren(...await people.link(place.org));
        } catch (error) {
            fail(error);
        }
    }) }, 'Make an invitation link');

    const render = (): void => {
        const owner = place.role === 'owner';
        submit.hidden = !owner;
        submit.textContent = place.personal ? 'Share' : 'Invite';
        close.textContent = place.personal ? 'Cancel' : 'Close';
        people.who.required = !place.personal;
        if (place.personal) {
            content.replaceChildren(
                h('p', {}, 'Only you see this project now. Shared, it moves to a workspace, whose members see it with their role.'),
                ...workspace.elements.filter((element) => element !== null),
                field('First person to invite (optional)', people.element));
            return;
        }
        content.replaceChildren(
            h('p', {}, 'In the workspace ', h('strong', {}, place.org_name), place.visibility === 'private'
                ? ', but private: only its owners and whoever created the project see it. An owner changes that in the project’s settings.'
                : '. Its members see this project, and every other one there that is not private.'),
            h('ul', { class: 'ws-members', 'aria-label': 'Members', tabindex: '0' }, ...members.map(memberRow)),
            ...owner ? [field('Invite', people.element), link]
                : [h('p', { class: 'vf-muted' }, `Only an owner of ${place.org_name} can invite people.`)]);
    };

    const share = async (): Promise<void> => {
        if (place.personal) {
            const org = await workspace.choose();
            await call('POST', `${project(folder)}/transfer`, { org });
            moved = true;
            place = await readPlace();
            members = await api.orgs.members(place.org);
            render();
        }
        if (people.named()) {
            const passOn = await people.add(place.org, members);
            people.clear();
            said.replaceChildren(...passOn);
            members = await api.orgs.members(place.org);
            render();
        }
    };
    onSubmit(form, () => {
        said.replaceChildren();
        return share().catch(fail);
    });
    render();
    initSelects(form);
    await openDialog(dialog, submit.hidden ? close : people.who);
    // Its workspace is all over the page: the cards, the team's queues, the settings.
    if (moved) location.reload();
}
