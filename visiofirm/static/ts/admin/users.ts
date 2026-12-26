/** The accounts of the install, and what an administrator can do to one. */
import { h, plural, requireId } from '../core/dom.js';
import { vfConfirm } from '../ui/dialog.js';
import { initSelects, refreshSelect } from '../ui/select.js';
import { notifyError } from '../ui/tray.js';
import { ago } from './format.js';
import { head, picker, pill, searchField, table } from './parts.js';
import { get, send, show, type Section } from './requests.js';
import type { AdminUser, UserActionName } from './types.js';

/** Ask, then act on an account; resolves false when the administrator cancelled. */
export async function actOn(user: AdminUser, action: UserActionName): Promise<boolean> {
    const name = user.username;
    // [question, what follows, the button, whether it takes something away]
    const words: Record<UserActionName, [string, string, string, boolean]> = {
        disable: [`Disable ${name}?`, 'They are signed out and their tokens stop working.', 'Disable', true],
        enable: [`Enable ${name} again?`, 'They can sign in again.', 'Enable', false],
        reset_two_factor: [`Turn off two-step sign-in for ${name}?`, 'Their recovery codes become void.', 'Turn off', true],
        make_admin: [`Make ${name} an install administrator?`, 'They can change everything on this console.', 'Make administrator', false],
        remove_admin: [`Remove ${name} from the administrators?`, 'They keep their account and their workspaces.', 'Remove', true],
        sign_out_everywhere: [`Sign ${name} out of every browser?`, 'Their tokens keep working.', 'Sign out', true],
    };
    const [title, body, confirm, danger] = words[action];
    if (!(await vfConfirm({ title, body, confirm, danger }))) return false;
    await send('POST', `/users/${user.id}`, { action });
    return true;
}

const STATUSES: ReadonlyArray<readonly [value: string, text: string, has: (user: AdminUser) => boolean]> = [
    ['', 'All statuses', () => true],
    ['active', 'Active', (user) => !user.disabled],
    ['disabled', 'Disabled', (user) => user.disabled],
    ['no2fa', 'No two-step sign-in', (user) => !user.two_factor],
    ['admin', 'Administrators', (user) => user.admin],
];

function actionMenu(user: AdminUser): HTMLSelectElement {
    const choices: Array<[UserActionName, string]> = [
        user.disabled ? ['enable', 'Enable'] : ['disable', 'Disable'],
        ['reset_two_factor', 'Reset two-step sign-in'],
        user.admin ? ['remove_admin', 'Remove administrator'] : ['make_admin', 'Make administrator'],
        ['sign_out_everywhere', 'Sign out everywhere'],
    ];
    const isMe = user.id === Number(requireId('admin-console').dataset.me);
    const menu = h('select', { class: 'vf-select adm-actions', 'data-size': 'sm', 'aria-label': `Actions for ${user.username}`, 'data-user': user.username },
        h('option', { value: '' }, 'Actions…'),
        ...choices.map(([value, text]) => h('option', {
            value, disabled: isMe && (value === 'disable' || value === 'remove_admin'),
        }, text)));
    menu.addEventListener('change', async () => {
        const chosen = choices.find(([value]) => value === menu.value);
        menu.value = '';
        refreshSelect(menu);
        if (!chosen) return;
        try {
            if (await actOn(user, chosen[0])) await show('users');
        } catch (error) {
            notifyError(`Could not change ${user.username}`, error);
        }
    });
    return menu;
}

const userRow = (user: AdminUser): Array<string | Node> => [
    h('div', { class: 'adm-user' }, h('span', { class: 'adm-avatar' }, user.username.slice(0, 2).toUpperCase()),
        h('span', {}, h('b', {}, user.username), user.admin ? pill('admin', 'admin') : null, h('small', {}, user.email))),
    String(user.organisations),
    user.two_factor ? pill('on', 'ok') : pill('off', 'warn'),
    ago(user.last_seen_at),
    String(user.projects),
    user.disabled ? pill('disabled', 'bad') : pill('active', 'ok'),
    actionMenu(user),
];

export const users: Section = async (main) => {
    const all = await get<AdminUser[]>('/users');
    const holder = h('div', {});
    const draw = (): void => {
        const needle = search.value.trim().toLowerCase();
        const has = STATUSES.find(([value]) => value === status.value)?.[2];
        const shown = all.filter((user) => (!needle || `${user.username} ${user.email} ${user.name}`.toLowerCase().includes(needle)) && has?.(user));
        holder.replaceChildren(table(['User', 'Workspaces', 'Two-step', 'Last seen', 'Projects', 'Status', ''], shown.map(userRow), 'No account matches.'));
        initSelects(holder);
    };
    const search = searchField('Search name, username or email', 'Search users', draw);
    const status = picker('Status', STATUSES.map(([value, text]) => [value, text] as const), draw);
    main.replaceChildren(head('Users', `${plural(all.length, 'account')} on this install.`), h('div', { class: 'adm-toolbar' }, search, status), holder);
    draw();
};
