/** Who may join, who administers, and the admin tokens for automation. */
import { errorText, h } from '../core/dom.js';
import { whileBusy } from '../ui/busy.js';
import { vfConfirm } from '../ui/dialog.js';
import { refreshSelect } from '../ui/select.js';
import { notifyError } from '../ui/tray.js';
import { ago } from './format.js';
import { head, panel, pill, switchRow, table } from './parts.js';
import { get, send, show, type Section } from './requests.js';
import type { AdminToken, AdminUser, Settings, SignupMode } from './types.js';
import { actOn } from './users.js';

const MODES: ReadonlyArray<readonly [SignupMode, string, string]> = [
    ['open', 'Open', 'Anyone who reaches this server can create an account.'],
    ['invite', 'Invite only', 'Accounts are created from an invitation a workspace owner made.'],
    ['closed', 'Closed', 'Nobody signs up, not even with an invitation; accounts come from the command line or single sign-on.'],
];

function policyPanel({ signup }: Settings): HTMLElement {
    const save = async (mode: SignupMode, twoFactor: boolean): Promise<void> => {
        await send('PUT', '/signup', { mode, require_two_factor: twoFactor });
        await show('access');
    };
    const options = MODES.map(([mode, title, note]) => {
        const on = signup.mode === mode;
        return h('button', {
            type: 'button', role: 'radio', 'aria-checked': String(on), class: `adm-opt${on ? ' is-on' : ''}`, 'data-mode': mode,
            onclick: () => void save(mode, signup.require_two_factor)
                .catch((error: unknown) => notifyError('Could not change the sign-up policy', error)),
        }, h('div', {}, h('b', {}, title), h('small', {}, note)));
    });
    return panel('Sign-up policy', null, h('div', { role: 'radiogroup', 'aria-label': 'Sign-up policy' }, ...options,
        switchRow('require-2fa', 'Require two-step sign-in',
            'Everyone sets up an authenticator before using the app; until then the API refuses their browser, API keys and tokens alike. Service accounts are exempt.',
            signup.require_two_factor, (on) => save(signup.mode, on))));
}

function adminsPanel(people: AdminUser[]): HTMLElement {
    const admins = people.filter((user) => user.admin);
    const act = async (user: AdminUser, action: 'make_admin' | 'remove_admin', failure: string): Promise<void> => {
        try {
            if (await actOn(user, action)) await show('access');
        } catch (error) {
            notifyError(failure, error);
        }
    };
    const candidates = h('select', { class: 'vf-select', 'aria-label': 'Account to make administrator' },
        new Option('Add administrator…', ''),
        ...people.filter((user) => !user.admin && !user.disabled).map((user) => new Option(user.username, String(user.id))));
    candidates.addEventListener('change', () => {
        const chosen = people.find((user) => String(user.id) === candidates.value);
        candidates.value = '';
        refreshSelect(candidates);
        if (chosen) void act(chosen, 'make_admin', `Could not make ${chosen.username} an administrator`);
    });
    return panel('Administrators', ['users', 'All users'],
        h('ul', { class: 'adm-list' }, ...admins.map((user) => h('li', {},
            h('b', {}, user.username), pill('admin', 'admin'), h('span', { class: 'adm-spacer' }),
            h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm', disabled: admins.length === 1,
                onclick: () => void act(user, 'remove_admin', `Could not remove ${user.username} from the administrators`),
            }, 'Remove')))),
        candidates,
        h('p', { class: 'adm-note' }, 'At least one must remain. A workspace owner is not an administrator.'));
}

async function revoke({ id, name }: AdminToken): Promise<void> {
    if (!(await vfConfirm({ title: `Revoke ${name}?`, body: 'Anything using it stops working.', confirm: 'Revoke', danger: true }))) return;
    try {
        await send('DELETE', `/tokens/${id}`, null);
        await show('access');
    } catch (error) {
        notifyError(`Could not revoke ${name}`, error);
    }
}

const tokenTable = (tokens: AdminToken[]): HTMLElement =>
    table(['Name', 'Owner', 'Scopes', 'Last used', 'Expires', ''], tokens.map((token) => [
        h('b', {}, token.name), token.owner,
        h('span', { class: 'adm-scopes' }, ...token.scopes.map((scope) => pill(scope, scope === 'admin' ? 'admin' : ''))),
        ago(token.last_used_at), token.expires_at ? new Date(token.expires_at).toLocaleDateString() : 'never',
        h('button', { type: 'button', class: 'vf-btn vf-btn--sm', onclick: () => void revoke(token) }, 'Revoke'),
    ]), 'No admin token.');

function tokensPanel(tokens: AdminToken[]): HTMLElement {
    const list = h('div', {}, tokenTable(tokens));
    const created = h('div', { 'aria-live': 'polite' });
    const name = h('input', { class: 'vf-input', placeholder: 'Token name, e.g. nightly-report', 'aria-label': 'Token name', required: true });
    const expires = h('select', { class: 'vf-select adm-range', 'aria-label': 'Expires' },
        ...[['30', '30 days'], ['90', '90 days'], ['365', '1 year']].map(([value, text]) => new Option(text, value, false, value === '90')));
    const create = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary' }, 'Create admin token');
    const submit = async (): Promise<void> => {
        try {
            const made = await send<{ token: string }>('POST', '/tokens', { name: name.value.trim(), expires_in_days: Number(expires.value) });
            created.replaceChildren(h('p', { class: 'adm-note' }, 'Copy it now; it is shown once:'),
                h('input', { class: 'vf-input adm-secret', readonly: true, value: made.token, 'aria-label': 'New admin token' }));
            name.value = '';
        } catch (error) {
            created.replaceChildren(h('p', { class: 'vf-flash vf-flash-error' }, errorText(error)));
            return;
        }
        try {
            // Only the list: the section drawn again would take the token off the page.
            list.replaceChildren(tokenTable(await get<AdminToken[]>('/tokens')));
        } catch (error) {
            notifyError('The token is made, but the list could not be read again', error);
        }
    };
    const form = h('form', { class: 'adm-toolbar' }, name, expires, create);
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        void whileBusy(create, submit);
    });
    return panel('Admin tokens', null,
        h('p', { class: 'adm-note' }, 'A token with the admin scope reaches this console from scripts, the Python SDK, the CLI and MCP agents. It works only while its owner is an administrator.'),
        list, form, created,
        h('pre', { class: 'adm-code', tabindex: '0', 'aria-label': 'Example' }, `from visiofirm import Client\nadmin = Client("${location.origin}", api_key="vfp_…").admin\nadmin.overview(days=30)\nadmin.users(search="maria")\nadmin.set_signup("invite", require_two_factor=True)`));
}

export const access: Section = async (main) => {
    const [settings, people, tokens] = await Promise.all([
        get<Settings>('/settings'), get<AdminUser[]>('/users'), get<AdminToken[]>('/tokens'),
    ]);
    main.replaceChildren(
        head('Access & sign-up', 'Who may join, who administers, and the admin tokens for automation.'),
        h('div', { class: 'adm-row' }, policyPanel(settings), adminsPanel(people)),
        tokensPanel(tokens));
};
