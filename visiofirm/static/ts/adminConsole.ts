/**
 * The admin console at /admin: every number comes from /api/v1/admin, which
 * the SDK, the CLI and the agent tools read too. Sections switch in place;
 * each has its own address, so an overview panel links to its deeper page.
 */

import { request } from './api.js';
import { errorText, formatBytes, h, plural, requireId } from './dom.js';
import { TASKS } from './projectCatalog.js';
import type { SetupType } from './types.js';
import { emblem } from './emblem.js';

// ------------------------------------------------------------------ wire types
interface Kpis {
    users: number; active_users: number; disabled_users: number; organisations: number;
    projects: number; archived_projects: number; images: number; annotations: number;
    pending_predictions: number; storage_bytes: number; free_bytes: number;
}
interface UsageDay { day: string; people: number; accepted: number }
interface OrgUsage { org: string; name: string; people: number; accepted: number }
interface Usage { days: number; series: UsageDay[]; by_org: OrgUsage[]; note: string }
interface StorageItem { name: string; org: string | null; bytes: number }
interface TypeCount { key: SetupType; count: number }
interface LiveJob { id: string; kind: string; state: string; progress: number; owner: string | null }
interface ConnectedAgent { name: string; owner: string; last_used_at: string | null }
interface Live {
    jobs: LiveJob[]; sessions: number; segmenter_loaded: boolean; weights: StorageItem[];
    agent_sessions: number; agents: ConnectedAgent[];
}
interface AuditEntry {
    id: number; ts: string; username: string | null; actor: string; channel: string;
    action: string; target: string | null; details: Record<string, unknown>;
}
interface Overview {
    kpis: Kpis; usage: Usage; storage_by_org: StorageItem[]; projects_by_type: TypeCount[];
    live: Live; attention: string[]; recent: AuditEntry[];
}
interface AdminUser {
    id: number; username: string; email: string; name: string; created_at: string | null;
    last_seen_at: string | null; admin: boolean; disabled: boolean; two_factor: boolean;
    organisations: number; projects: number;
}
interface AdminOrg {
    slug: string; name: string; personal: boolean; owners: string[]; members: number;
    projects: number; bytes: number; created_at: string;
}
interface AdminProject {
    name: string; title: string; org: string; setup_type: SetupType; images: number; bytes: number;
    created_by: string | null; created_at: string; archived: boolean;
}
interface Storage {
    total_bytes: number; free_bytes: number; projects_bytes: number; weights_bytes: number;
    database_bytes: number | null; by_org: StorageItem[]; by_project: StorageItem[];
}
type SignupMode = 'open' | 'invite' | 'closed';
interface Settings {
    agents_enabled: boolean; agents_may_administer: boolean; install_admins: number[];
    signup: { mode: SignupMode; require_two_factor: boolean };
}
interface AdminToken {
    id: number; name: string; owner: string; scopes: string[]; last_used_at: string | null;
    expires_at: string | null; created_at: string;
}
type UserActionName = 'disable' | 'enable' | 'reset_two_factor' | 'make_admin' | 'remove_admin' | 'sign_out_everywhere';

const get = <T>(path: string, query: Record<string, string | number | null> = {}): Promise<T> =>
    request<T>('GET', `/admin${path}`, { query });
const send = <T>(method: string, path: string, json: unknown): Promise<T> => request<T>(method, `/admin${path}`, { json });

// --------------------------------------------------------------------- format
function compact(value: number): string {
    return new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(value);
}

function ago(iso: string | null): string {
    if (!iso) return 'never';
    const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
    if (minutes < 1) return 'just now';
    if (minutes < 60) return `${minutes} min ago`;
    if (minutes < 60 * 24) return `${Math.round(minutes / 60)} h ago`;
    const days = Math.round(minutes / 1440);
    return days === 1 ? 'yesterday' : `${days} days ago`;
}

const typeName = (setupType: SetupType): string => TASKS[setupType].name;

// ----------------------------------------------------------------- building
const pill = (text: string, kind = ''): HTMLElement => h('span', { class: `adm-pill${kind ? ` adm-pill--${kind}` : ''}` }, text);

function head(title: string, sub: string, ...actions: HTMLElement[]): HTMLElement {
    return h('div', { class: 'adm-head' }, h('div', {}, h('h1', {}, title), h('p', {}, sub)), h('span', { class: 'adm-spacer' }), ...actions);
}

function panel(title: string, link: [string, string] | null, ...body: Array<Node | null>): HTMLElement {
    return h('section', { class: 'adm-panel' },
        h('h3', {}, title, h('span', { class: 'adm-spacer' }),
            link ? h('a', { href: `/admin/${link[0]}`, 'data-section': link[0] }, link[1]) : null),
        ...body);
}

function kv(rows: Array<[string, string | Node]>): HTMLElement {
    const list = h('dl', { class: 'adm-kv' });
    for (const [key, value] of rows) list.append(h('dt', {}, key), h('dd', {}, value));
    return list;
}

function table(headers: string[], rows: Array<Array<string | Node>>, empty: string): HTMLElement {
    const body = h('tbody', {});
    for (const cells of rows) body.append(h('tr', {}, ...cells.map((cell) => h('td', {}, cell))));
    if (!rows.length) body.append(h('tr', {}, h('td', { colspan: String(headers.length), class: 'adm-empty' }, empty)));
    return h('div', { class: 'adm-panel adm-table' }, h('table', {}, h('thead', {}, h('tr', {}, ...headers.map((x) => h('th', {}, x)))), body));
}

function range(days: number, change: (days: number) => void): HTMLSelectElement {
    const select = h('select', { class: 'vf-input adm-range', 'aria-label': 'Period' });
    for (const value of [7, 30, 90, 365]) select.append(new Option(`Last ${value} days`, String(value), false, value === days));
    select.addEventListener('change', () => change(Number(select.value)));
    return select;
}

function chart(usage: Usage, tall = false): HTMLElement {
    const top = Math.max(1, ...usage.series.map((d) => d.people + d.accepted));
    const bars = h('div', { class: `adm-chart${tall ? ' adm-chart--tall' : ''}`, role: 'img', 'aria-label': 'Work per day' });
    for (const day of usage.series) {
        const column = h('div', { class: 'adm-col', title: `${day.day}: ${day.people} by people, ${day.accepted} accepted` });
        column.style.height = `${(100 * (day.people + day.accepted)) / top}%`;
        const people = h('span', { class: 'adm-col__people' });
        people.style.flexGrow = String(day.people);
        const accepted = h('span', { class: 'adm-col__accepted' });
        accepted.style.flexGrow = String(day.accepted);
        column.append(people, accepted);
        bars.append(column);
    }
    const first = usage.series[0]?.day ?? '';
    const last = usage.series[usage.series.length - 1]?.day ?? '';
    const total = usage.series.reduce((sum, d) => sum + d.people + d.accepted, 0);
    return h('div', {},
        total ? bars : h('p', { class: 'adm-empty' }, 'Nothing finished or accepted in this period yet.'),
        h('div', { class: 'adm-axis' }, h('span', {}, first), h('span', {}, last)),
        h('div', { class: 'adm-legend' },
            h('span', {}, h('i', { class: 'adm-col__people' }), 'Finished by people'),
            h('span', {}, h('i', { class: 'adm-col__accepted' }), 'Accepted from models & agents')));
}

const SHADES = ['#0d9488', '#2563eb', '#d97706', '#7c3aed', '#db2777', '#94a3b8'];

/** A stacked bar and its legend: the largest items, each in its own shade. */
function shares(items: StorageItem[]): HTMLElement[] {
    const shown = items.filter((i) => i.bytes > 0).slice(0, SHADES.length);
    if (!shown.length) return [h('p', { class: 'adm-empty' }, 'No project data on disk yet.')];
    const stack = h('div', { class: 'adm-stack' });
    const list = h('dl', { class: 'adm-kv' });
    shown.forEach((item, index) => {
        const part = h('span', { title: item.name });
        part.style.flexGrow = String(item.bytes);
        part.style.background = SHADES[index];
        const swatch = h('i', { class: 'adm-swatch' });
        swatch.style.background = SHADES[index];
        stack.append(part);
        list.append(h('dt', {}, swatch, item.name), h('dd', {}, formatBytes(item.bytes)));
    });
    return [stack, list];
}

function auditRow(entry: AuditEntry): Array<string | Node> {
    const when = new Date(entry.ts);
    const via = entry.channel;  // already "agent" for the in-app assistant
    return [
        h('time', { datetime: entry.ts, title: when.toLocaleString() }, ago(entry.ts)),
        entry.username ?? '–',
        pill(via === 'api' ? 'API / SDK' : via === 'mcp' ? 'MCP agent' : via, via === 'mcp' || via === 'agent' ? 'agent' : ''),
        entry.action,
        entry.target ?? '',
    ];
}

// ------------------------------------------------------------------ sections
type Render = (main: HTMLElement) => Promise<void>;

let days = 30;

const overview: Render = async (main) => {
    const data = await get<Overview>('/overview', { days });
    const k = data.kpis;
    const tile = (label: string, value: string, note: string, section: string): HTMLElement =>
        h('a', { class: 'adm-kpi', href: `/admin/${section}`, 'data-section': section },
            h('span', { class: 'adm-kpi__label' }, label), h('span', { class: 'adm-kpi__value' }, value),
            h('span', { class: 'adm-kpi__note' }, note));
    const live = data.live;
    const running = live.jobs.filter((j) => j.state === 'running').length;
    main.replaceChildren(
        head('Overview', `The whole install at a glance, last ${days} days.`, range(days, (d) => { days = d; void show('overview'); })),
        h('div', { class: 'adm-kpis' },
            tile('Users', String(k.users), k.disabled_users ? `${k.disabled_users} disabled` : 'none disabled', 'users'),
            tile('Active, 7 days', String(k.active_users), k.users ? `${Math.round((100 * k.active_users) / k.users)}% of users` : '', 'users'),
            tile('Organisations', String(k.organisations), 'shared workspaces', 'orgs'),
            tile('Projects', String(k.projects), `${k.archived_projects} archived`, 'projects'),
            tile('Annotations', compact(k.annotations), `${compact(k.pending_predictions)} predictions waiting`, 'usage'),
            tile('Storage', formatBytes(k.storage_bytes), `${formatBytes(k.free_bytes)} free on disk`, 'system')),
        h('div', { class: 'adm-row' },
            panel('Work per day', ['usage', 'By organisation'], chart(data.usage)),
            panel('Needs attention', ['access', 'Access & sign-up'],
                data.attention.length
                    ? h('div', {}, ...data.attention.map((text) => h('p', { class: 'adm-alert' }, text)))
                    : h('p', { class: 'adm-empty' }, 'Nothing needs attention.'))),
        h('div', { class: 'adm-row3' },
            panel('Storage by organisation', ['system', 'Details'], ...shares(data.storage_by_org)),
            panel('Projects by type', ['projects', 'All projects'],
                data.projects_by_type.length
                    ? kv(data.projects_by_type.map((c) => [typeName(c.key), String(c.count)]))
                    : h('p', { class: 'adm-empty' }, 'No project yet.')),
            panel('Live now', ['system', 'Jobs & models'], kv([
                ['Signed-in sessions', String(live.sessions)],
                ['Background jobs', `${running} running · ${live.jobs.length - running} queued`],
                ['Agents working', String(live.agent_sessions)],
                ['MCP clients with a token', String(live.agents.length)],
                ['Click model', live.segmenter_loaded ? 'loaded' : 'not loaded'],
            ]))),
        panel('Recent activity', ['audit', 'Audit log'],
            data.recent.length
                ? h('ul', { class: 'adm-feed' }, ...data.recent.map((e) =>
                    h('li', {}, h('time', { datetime: e.ts }, ago(e.ts)),
                        h('span', {}, h('b', {}, e.username ?? 'system'), ` ${e.action} `, e.target ? h('b', {}, e.target) : null,
                            ` · ${e.channel}`))))
                : h('p', { class: 'adm-empty' }, 'No audited action yet.')),
    );
};

const usageSection: Render = async (main) => {
    const orgs = await get<AdminOrg[]>('/orgs', { include_bytes: 'false' });
    const orgSelect = h('select', { class: 'vf-input adm-range', 'aria-label': 'Organisation' });
    orgSelect.append(new Option('All organisations', ''));
    for (const org of orgs) orgSelect.append(new Option(org.personal ? `${org.name} (personal)` : org.name, org.slug));
    const body = h('div', {});
    const load = async (): Promise<void> => {
        const usage = await get<Usage>('/usage', { days, org: orgSelect.value || null });
        const total = usage.series.reduce((s, d) => s + d.people, 0);
        const accepted = usage.series.reduce((s, d) => s + d.accepted, 0);
        body.replaceChildren(
            panel(`Work per day · ${plural(total, 'item')} by people, ${accepted} accepted`, null, chart(usage, true),
                h('p', { class: 'adm-note' }, usage.note)),
            table(['Organisation', 'Finished by people', 'Accepted predictions'],
                usage.by_org.map((o) => [o.name, String(o.people), String(o.accepted)]), 'No work in this period.'),
        );
    };
    orgSelect.addEventListener('change', () => void load());
    main.replaceChildren(
        head('Usage', 'Work over time, by people and by accepted predictions, per organisation.',
            orgSelect, range(days, (d) => { days = d; void load(); })),
        body,
    );
    await load();
};

async function act(user: AdminUser, action: UserActionName): Promise<void> {
    const words: Record<UserActionName, string> = {
        disable: `Disable ${user.username}? They are signed out and their tokens stop working.`,
        enable: `Enable ${user.username} again?`,
        reset_two_factor: `Turn off two-step sign-in for ${user.username}? Their recovery codes become void.`,
        make_admin: `Make ${user.username} an install administrator?`,
        remove_admin: `Remove ${user.username} from the administrators?`,
        sign_out_everywhere: `Sign ${user.username} out of every browser?`,
    };
    if (!confirm(words[action])) return;
    await send('POST', `/users/${user.id}`, { action });
}

const users: Render = async (main) => {
    const all = await get<AdminUser[]>('/users');
    const search = h('input', { class: 'vf-input', placeholder: 'Search name, username or email', 'aria-label': 'Search users' });
    const status = h('select', { class: 'vf-input adm-range', 'aria-label': 'Status' });
    for (const [value, text] of [['', 'All statuses'], ['active', 'Active'], ['disabled', 'Disabled'], ['no2fa', 'No two-step sign-in'], ['admin', 'Administrators']]) {
        status.append(new Option(text, value));
    }
    const holder = h('div', {});
    const me = Number(requireId('admin-console').dataset.me);
    const draw = (): void => {
        const needle = search.value.trim().toLowerCase();
        const shown = all.filter((u) => (!needle || `${u.username} ${u.email} ${u.name}`.toLowerCase().includes(needle))
            && (status.value === '' || (status.value === 'active' && !u.disabled) || (status.value === 'disabled' && u.disabled)
                || (status.value === 'no2fa' && !u.two_factor) || (status.value === 'admin' && u.admin)));
        holder.replaceChildren(table(['User', 'Organisations', 'Two-step', 'Last seen', 'Projects', 'Status', ''], shown.map((u) => {
            const actions = h('select', { class: 'vf-input adm-actions', 'aria-label': `Actions for ${u.username}`, 'data-user': u.username });
            actions.append(new Option('Actions…', ''));
            const choices: Array<[UserActionName, string]> = [
                u.disabled ? ['enable', 'Enable'] : ['disable', 'Disable'],
                ['reset_two_factor', 'Reset two-step sign-in'],
                u.admin ? ['remove_admin', 'Remove administrator'] : ['make_admin', 'Make administrator'],
                ['sign_out_everywhere', 'Sign out everywhere'],
            ];
            for (const [value, text] of choices) {
                const option = new Option(text, value);
                option.disabled = u.id === me && (value === 'disable' || value === 'remove_admin');
                actions.append(option);
            }
            actions.addEventListener('change', async () => {
                const chosen = choices.find(([value]) => value === actions.value);
                actions.value = '';
                if (!chosen) return;
                try {
                    await act(u, chosen[0]);
                    await show('users');
                } catch (error) {
                    alert(errorText(error));
                }
            });
            return [
                h('div', { class: 'adm-user' }, h('span', { class: 'adm-avatar' }, u.username.slice(0, 2).toUpperCase()),
                    h('span', {}, h('b', {}, u.username), u.admin ? pill('admin', 'admin') : null, h('small', {}, u.email))),
                String(u.organisations),
                u.two_factor ? pill('on', 'ok') : pill('off', 'warn'),
                ago(u.last_seen_at),
                String(u.projects),
                u.disabled ? pill('disabled', 'bad') : pill('active', 'ok'),
                actions,
            ];
        }), 'No account matches.'));
    };
    search.addEventListener('input', draw);
    status.addEventListener('change', draw);
    main.replaceChildren(head('Users', `${plural(all.length, 'account')} on this install.`), h('div', { class: 'adm-toolbar' }, search, status), holder);
    draw();
};

const orgsSection: Render = async (main) => {
    const all = await get<AdminOrg[]>('/orgs');
    const shared = all.filter((o) => !o.personal);
    const personal = all.filter((o) => o.personal);
    const rows: Array<Array<string | Node>> = shared.map((o) => [
        h('div', { class: 'adm-user' }, emblem(o.slug), h('b', {}, o.name)),
        o.owners.join(', ') || '–', String(o.members), String(o.projects), formatBytes(o.bytes),
    ]);
    if (personal.length) {
        rows.push([
            h('div', { class: 'adm-user' }, h('span', { class: 'vf-emblem vf-emblem--all' }, '∗'),
                h('b', {}, 'Personal workspaces'), h('small', {}, plural(personal.length, 'account'))),
            '–', '–', String(personal.reduce((s, o) => s + o.projects, 0)), formatBytes(personal.reduce((s, o) => s + o.bytes, 0)),
        ]);
    }
    main.replaceChildren(
        head('Organisations', 'Shared workspaces, their owners and what they hold.'),
        table(['Organisation', 'Owners', 'Members', 'Projects', 'Storage'], rows, 'No organisation yet.'),
    );
};

const projectsSection: Render = async (main) => {
    const all = await get<AdminProject[]>('/projects');
    const search = h('input', { class: 'vf-input', placeholder: 'Search projects', 'aria-label': 'Search projects' });
    const org = h('select', { class: 'vf-input adm-range', 'aria-label': 'Workspace' });
    org.append(new Option('All workspaces', ''));
    for (const slug of [...new Set(all.map((p) => p.org))].sort()) org.append(new Option(slug, slug));
    const kind = h('select', { class: 'vf-input adm-range', 'aria-label': 'Type' });
    kind.append(new Option('All types', ''));
    for (const type of [...new Set(all.map((p) => p.setup_type))].sort()) kind.append(new Option(typeName(type), type));
    const holder = h('div', {});
    const draw = (): void => {
        const needle = search.value.trim().toLowerCase();
        const shown = all.filter((p) => (!needle || `${p.title} ${p.name}`.toLowerCase().includes(needle))
            && (!org.value || p.org === org.value) && (!kind.value || p.setup_type === kind.value));
        holder.replaceChildren(table(['Project', 'Workspace', 'Type', 'Items', 'Storage', 'Created', ''], shown.map((p) => [
            h('b', {}, p.title), p.org, typeName(p.setup_type), p.images.toLocaleString(), formatBytes(p.bytes),
            `${ago(p.created_at)}${p.created_by ? ` by ${p.created_by}` : ''}`, p.archived ? pill('archived', 'warn') : '',
        ]), 'No project matches.'));
    };
    for (const control of [search, org, kind]) control.addEventListener(control === search ? 'input' : 'change', draw);
    main.replaceChildren(
        head('Projects', 'Across every workspace. You see names and sizes here; opening a project still needs membership of its organisation.'),
        h('div', { class: 'adm-toolbar' }, search, org, kind), holder);
    draw();
};

function switchRow(id: string, title: string, note: string, checked: boolean, change: (on: boolean) => Promise<void>): HTMLElement {
    const input = h('input', { type: 'checkbox', id, 'aria-label': title });
    input.checked = checked;
    input.addEventListener('change', () => void change(input.checked).catch((error) => {
        input.checked = !input.checked;
        alert(errorText(error));
    }));
    return h('div', { class: 'adm-opt adm-opt--static' }, h('div', {}, h('b', {}, title), h('small', {}, note)),
        h('label', { class: 'vf-switch' }, input, h('span', {})));
}

const access: Render = async (main) => {
    const [settings, people, tokens] = await Promise.all([
        get<Settings>('/settings'), get<AdminUser[]>('/users'), get<AdminToken[]>('/tokens'),
    ]);
    const modes: Array<[SignupMode, string, string]> = [
        ['open', 'Open', 'Anyone who reaches this server can create an account.'],
        ['invite', 'Invite only', 'Accounts are created from an invitation an organisation owner made.'],
        ['closed', 'Closed', 'Nobody signs up, not even with an invitation; accounts come from the command line or single sign-on.'],
    ];
    const policy = h('div', { role: 'radiogroup', 'aria-label': 'Sign-up policy' });
    const save = async (mode: SignupMode, twoFactor: boolean): Promise<void> => {
        await send('PUT', '/signup', { mode, require_two_factor: twoFactor });
        await show('access');
    };
    for (const [mode, title, note] of modes) {
        const option = h('button', { type: 'button', role: 'radio', 'aria-checked': String(settings.signup.mode === mode),
            class: `adm-opt${settings.signup.mode === mode ? ' is-on' : ''}`, 'data-mode': mode },
            h('div', {}, h('b', {}, title), h('small', {}, note)));
        option.addEventListener('click', () => void save(mode, settings.signup.require_two_factor).catch((e) => alert(errorText(e))));
        policy.append(option);
    }
    policy.append(switchRow('require-2fa', 'Require two-step sign-in',
        'Everyone sets up an authenticator before using the app; until then the API refuses their browser, API keys and tokens alike. Service accounts are exempt.',
        settings.signup.require_two_factor, (on) => save(settings.signup.mode, on)));

    const admins = people.filter((u) => u.admin);
    const candidates = h('select', { class: 'vf-input', 'aria-label': 'Account to make administrator' });
    candidates.append(new Option('Add administrator…', ''));
    for (const u of people.filter((x) => !x.admin && !x.disabled)) candidates.append(new Option(u.username, String(u.id)));
    candidates.addEventListener('change', async () => {
        const chosen = people.find((u) => String(u.id) === candidates.value);
        if (chosen) await act(chosen, 'make_admin').then(() => show('access'), (e) => alert(errorText(e)));
    });

    const created = h('div', { 'aria-live': 'polite' });
    const name = h('input', { class: 'vf-input', placeholder: 'Token name, e.g. nightly-report', 'aria-label': 'Token name', required: true });
    const expires = h('select', { class: 'vf-input adm-range', 'aria-label': 'Expires' });
    for (const [value, text] of [['30', '30 days'], ['90', '90 days'], ['365', '1 year']]) expires.append(new Option(text, value, false, value === '90'));
    const form = h('form', { class: 'adm-toolbar' }, name, expires, h('button', { type: 'submit', class: 'vf-btn vf-btn--primary' }, 'Create admin token'));
    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        try {
            const made = await send<{ token: string }>('POST', '/tokens', { name: name.value.trim(), expires_in_days: Number(expires.value) });
            created.replaceChildren(h('p', { class: 'adm-note' }, 'Copy it now; it is shown once:'),
                h('input', { class: 'vf-input adm-secret', readonly: true, value: made.token, 'aria-label': 'New admin token' }));
        } catch (error) {
            created.replaceChildren(h('p', { class: 'vf-flash vf-flash-error' }, errorText(error)));
        }
    });

    main.replaceChildren(
        head('Access & sign-up', 'Who may join, who administers, and the admin tokens for automation.'),
        h('div', { class: 'adm-row' },
            panel('Sign-up policy', null, policy),
            panel('Administrators', ['users', 'All users'],
                h('ul', { class: 'adm-list' }, ...admins.map((u) => {
                    const remove = h('button', { type: 'button', class: 'vf-btn vf-btn--sm' }, 'Remove');
                    remove.disabled = admins.length === 1;
                    remove.addEventListener('click', () => void act(u, 'remove_admin').then(() => show('access'), (e) => alert(errorText(e))));
                    return h('li', {}, h('b', {}, u.username), pill('admin', 'admin'), h('span', { class: 'adm-spacer' }), remove);
                })),
                candidates,
                h('p', { class: 'adm-note' }, 'At least one must remain. An organisation owner is not an administrator.'))),
        panel('Admin tokens', null,
            h('p', { class: 'adm-note' }, 'A token with the admin scope reaches this console from scripts, the Python SDK, the CLI and MCP agents. It works only while its owner is an administrator.'),
            table(['Name', 'Owner', 'Scopes', 'Last used', 'Expires', ''], tokens.map((t) => {
                const revoke = h('button', { type: 'button', class: 'vf-btn vf-btn--sm' }, 'Revoke');
                revoke.addEventListener('click', () => {
                    if (confirm(`Revoke ${t.name}?`)) void send('DELETE', `/tokens/${t.id}`, null).then(() => show('access'), (e) => alert(errorText(e)));
                });
                return [h('b', {}, t.name), t.owner, h('span', { class: 'adm-scopes' }, ...t.scopes.map((s) => pill(s, s === 'admin' ? 'admin' : ''))),
                    ago(t.last_used_at), t.expires_at ? new Date(t.expires_at).toLocaleDateString() : 'never', revoke];
            }), 'No admin token.'),
            form, created,
            h('pre', { class: 'adm-code' }, `from visiofirm import Client\nadmin = Client("${location.origin}", api_key="vfp_…").admin\nadmin.overview(days=30)\nadmin.users(search="maria")\nadmin.set_signup("invite", require_two_factor=True)`)),
    );
};

const agents: Render = async (main) => {
    const [settings, live] = await Promise.all([get<Settings>('/settings'), get<Live>('/live')]);
    const feedback = h('div', { id: 'agents-feedback', 'aria-live': 'polite' });
    main.replaceChildren(
        head('Agents & MCP', 'The assistant and external agents, install-wide.'),
        h('div', { class: 'adm-row' },
            panel('Policy', null,
                switchRow('agents-toggle', 'Agents and MCP enabled', 'Off removes the chat panel and refuses every MCP client, at once.',
                    settings.agents_enabled, async (on) => {
                        await send('PUT', '/settings/agents', { enabled: on });
                        feedback.replaceChildren(h('div', { class: 'vf-flash vf-flash-ok' }, on
                            ? 'Agents are on: the chat panel and MCP work for everyone with access.'
                            : 'Agents are off: no chat panel, and MCP clients are refused, on this whole install.'));
                    }),
                switchRow('agents-admin-toggle', 'Agents may use admin tokens',
                    "Lets the assistant and MCP agents run this console's tools with an administrator's token. Off by default.",
                    settings.agents_may_administer, async (on) => { await send('PUT', '/settings/agents-administer', { enabled: on }); }),
                feedback),
            panel('Connected agents', null, live.agents.length
                ? kv(live.agents.map((a) => [`${a.name} · ${a.owner}`, ago(a.last_used_at)]))
                : h('p', { class: 'adm-empty' }, 'No MCP client holds a token.'))),
    );
};

const system: Render = async (main) => {
    const [storage, live] = await Promise.all([get<Storage>('/storage'), get<Live>('/live')]);
    const root = requireId('admin-console');
    const other = Math.max(0, storage.total_bytes - storage.projects_bytes - storage.weights_bytes);
    main.replaceChildren(
        head('System & storage', 'The server, its disk, its models and its jobs.'),
        h('div', { class: 'adm-row3' },
            panel('Server', null, kv([
                ['Version', root.dataset.version ?? ''],
                ['Database', `${root.dataset.database ?? ''}${storage.database_bytes !== null ? ` · ${formatBytes(storage.database_bytes)}` : ''}`],
                ['Signed-in sessions', String(live.sessions)],
            ])),
            panel('Disk', null, ...shares([
                { name: 'Project data', org: null, bytes: storage.projects_bytes },
                { name: 'Model weights', org: null, bytes: storage.weights_bytes },
                { name: 'Database, uploads & cache', org: null, bytes: other },
                { name: 'Free', org: null, bytes: storage.free_bytes },
            ])),
            panel('Models', null, kv([
                ['Click model', live.segmenter_loaded ? pill('loaded', 'ok') : pill('not loaded')],
                ...live.weights.map((w): [string, string | Node] => [w.name, `${formatBytes(w.bytes)} on disk`]),
            ]))),
        h('h2', { class: 'adm-h2' }, 'Background jobs'),
        table(['Job', 'Kind', 'State', 'Progress', 'Started by'], live.jobs.map((j) => [
            j.id.slice(0, 8), j.kind, j.state, `${Math.round(j.progress)}%`, j.owner ?? 'system',
        ]), 'No job running.'),
        h('h2', { class: 'adm-h2' }, 'Storage by project'),
        table(['Project', 'Workspace', 'Storage'], storage.by_project.map((p) => [p.name, p.org ?? '', formatBytes(p.bytes)]), 'No project yet.'),
    );
};

const audit: Render = async (main) => {
    const search = h('input', { class: 'vf-input', placeholder: 'Filter by user, action or target', 'aria-label': 'Filter the audit log' });
    const channel = h('select', { class: 'vf-input adm-range', 'aria-label': 'Channel' });
    for (const [value, text] of [['', 'Any channel'], ['web', 'Web'], ['api', 'API / SDK'], ['cli', 'CLI'], ['mcp', 'MCP agent'], ['agent', 'Assistant'], ['system', 'System']]) {
        channel.append(new Option(text, value));
    }
    const holder = h('div', {});
    const load = async (): Promise<void> => {
        const entries = await get<AuditEntry[]>('/audit', { q: search.value.trim() || null, channel: channel.value || null, limit: 300 });
        holder.replaceChildren(table(['When', 'Who', 'Via', 'Action', 'Target'], entries.map(auditRow), 'Nothing recorded yet.'));
    };
    let timer = 0;
    search.addEventListener('input', () => {
        window.clearTimeout(timer);
        timer = window.setTimeout(() => { void load(); }, 250);
    });
    channel.addEventListener('change', () => void load());
    main.replaceChildren(
        head('Audit log', 'Invitations, members, sign-ups, accounts, administrators, tokens, policy and projects moved or deleted: who did it, and through which channel.'),
        h('div', { class: 'adm-toolbar' }, search, channel), holder);
    await load();
};

const SECTIONS: Record<string, Render> = {
    overview, usage: usageSection, users, orgs: orgsSection, projects: projectsSection, access, agents, system, audit,
};

async function show(section: string, push = false): Promise<void> {
    const main = requireId('admin-main');
    const render = SECTIONS[section] ?? overview;
    document.querySelectorAll<HTMLAnchorElement>('.adm-nav').forEach((link) => {
        const on = link.dataset.section === section;
        link.classList.toggle('is-on', on);
        if (on) link.setAttribute('aria-current', 'page');
        else link.removeAttribute('aria-current');
    });
    if (push) history.pushState({ section }, '', `/admin/${section}`);
    main.dataset.section = section;
    main.setAttribute('aria-busy', 'true');
    try {
        await render(main);
    } catch (error) {
        main.replaceChildren(h('p', { class: 'vf-flash vf-flash-error' }, `Could not load this section: ${errorText(error)}`));
    } finally {
        main.removeAttribute('aria-busy');
    }
}

document.addEventListener('click', (event) => {
    const link = (event.target as Element).closest<HTMLAnchorElement>('a[data-section]');
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    void show(link.dataset.section ?? 'overview', true);
    window.scrollTo(0, 0);
});
window.addEventListener('popstate', () => void show(location.pathname.split('/')[2] || 'overview'));
void show(requireId('admin-console').dataset.section ?? 'overview');
