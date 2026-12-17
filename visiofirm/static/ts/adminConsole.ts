/**
 * The admin console at /admin: every number comes from /api/v1/admin, which
 * the SDK, the CLI and the agent tools read too. Sections switch in place;
 * each has its own address, so an overview panel links to its deeper page.
 */

import { request } from './api.js';
import { timeZone } from './days.js';
import { errorText, formatBytes, h, initPopover, plural, requireId } from './dom.js';
import { TASKS } from './projectCatalog.js';
import type { SetupType } from './types.js';
import { emblem } from './emblem.js';
import { dateRange, type DateSpan } from './ui/daterange.js';
import { vfConfirm } from './ui/dialog.js';
import { initSelects, refreshSelect } from './ui/select.js';
import { initSteppers } from './ui/stepper.js';
import { notifyError } from './ui/tray.js';
import { mountWebhooks } from './webhooks.js';

// ------------------------------------------------------------------ wire types
interface Kpis {
    users: number; active_users: number; disabled_users: number; organisations: number;
    projects: number; archived_projects: number; images: number; annotations: number;
    pending_predictions: number; storage_bytes: number; free_bytes: number; open_incidents: number;
}
interface UsageDay { day: string; people: number; accepted: number; rejected: number; seconds: number; accuracy: number | null }
interface OrgUsage { org: string; name: string; people: number; accepted: number; rejected: number; seconds: number; accuracy: number | null }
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
type IncidentSource = 'server' | 'browser' | 'job' | 'agent';
type IncidentStatus = 'open' | 'resolved' | 'ignored';
interface Incident {
    id: string; source: IncidentSource; status: IncidentStatus; title: string; message: string; culprit: string;
    release: string; first_seen: string; last_seen: string; count: number; people: number; daily: number[];
}
interface Crumb { ts: string; kind: 'api' | 'action' | 'nav'; message: string; status: number | null; ms: number | null }
interface IncidentEvent {
    id: number; ts: string; request_id: string | null; username: string | null; project: string | null;
    route: string | null; method: string | null; status: number | null; duration_ms: number | null;
    message: string; traceback: string; breadcrumbs: Crumb[]; context: Record<string, unknown>;
    user_agent: string | null; release: string; trace_id: string | null; trace_url: string | null;
}
interface IncidentDetail extends Incident { latest: IncidentEvent | null }
interface IncidentSummary {
    kpis: {
        open: number; new_today: number; events_24h: number; events_prev_24h: number; people_24h: number;
        active_users: number; browser_events_24h: number; browser_groups: number; job_events_24h: number;
        job_groups: number; requests_24h: number; server_errors_24h: number;
    };
    by_status: Record<IncidentStatus, number>; releases: string[]; projects: string[];
    exporters: { sentry: boolean; opentelemetry: boolean };
}
interface IncidentSettings { retention_days: number; max_events: number }
interface GithubIssue { title: string; body: string; url: string }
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
        h('h2', {}, title, h('span', { class: 'adm-spacer' }),
            link ? h('a', { href: `/admin/${link[0]}`, 'data-section': link[0] }, link[1]) : null),
        ...body);
}

/** A KPI tile; with a section, a link to it. */
function tile(label: string, value: string, note: string, section?: string): HTMLElement {
    const body = [h('span', { class: 'adm-kpi__label' }, label), h('span', { class: 'adm-kpi__value' }, value), h('span', { class: 'adm-kpi__note' }, note)];
    return section
        ? h('a', { class: 'adm-kpi', href: `/admin/${section}`, 'data-section': section }, ...body)
        : h('div', { class: 'adm-kpi' }, ...body);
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
    const select = h('select', { class: 'vf-select adm-range', 'data-size': 'sm', 'aria-label': 'Period' });
    for (const value of [7, 30, 90, 365]) select.append(new Option(`Last ${value} days`, String(value), false, value === days));
    select.addEventListener('change', () => change(Number(select.value)));
    return select;
}

function activeTime(seconds: number): string {
    if (!seconds) return '0 s';
    if (seconds < 60) return `${Math.round(seconds)} s`;
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return `${minutes} min`;
    return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

function accuracyText(value: number | null): string {
    return value === null ? '–' : `${Math.round(value * 100)}%`;
}

function chart(usage: Usage, tall = false): HTMLElement {
    const top = Math.max(1, ...usage.series.map((d) => d.people + d.accepted));
    const bars = h('div', { class: `adm-chart${tall ? ' adm-chart--tall' : ''}`, role: 'img', 'aria-label': 'Work per day' });
    for (const day of usage.series) {
        const column = h('div', {
            class: 'adm-col',
            'data-tip': `${day.day}: ${day.people} by people, ${day.accepted} accepted, ${activeTime(day.seconds)} active, ${accuracyText(day.accuracy)} accuracy`,
        });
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
        const part = h('span', { 'data-tip': item.name });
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
        h('time', { datetime: entry.ts, 'data-tip': when.toLocaleString() }, ago(entry.ts)),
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
    const data = await get<Overview>('/overview', { days, tz: timeZone });
    const k = data.kpis;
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
            tile('Storage', formatBytes(k.storage_bytes), `${formatBytes(k.free_bytes)} free on disk`, 'system'),
            tile('Open incidents', String(k.open_incidents), k.open_incidents ? 'unexpected errors to review' : 'nothing to review', 'incidents')),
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
    const orgSelect = h('select', { class: 'vf-select adm-range', 'data-size': 'sm', 'aria-label': 'Organisation' });
    orgSelect.append(new Option('All organisations', ''));
    for (const org of orgs) orgSelect.append(new Option(org.personal ? `${org.name} (personal)` : org.name, org.slug));
    const body = h('div', {});
    const load = async (): Promise<void> => {
        const usage = await get<Usage>('/usage', { days, tz: timeZone, org: orgSelect.value || null });
        const total = usage.series.reduce((s, d) => s + d.people, 0);
        const accepted = usage.series.reduce((s, d) => s + d.accepted, 0);
        const rejected = usage.series.reduce((s, d) => s + d.rejected, 0);
        const seconds = usage.series.reduce((s, d) => s + d.seconds, 0);
        const accuracy = accepted + rejected ? accepted / (accepted + rejected) : null;
        body.replaceChildren(
            panel(`Work per day · ${plural(total, 'item')} by people, ${accepted} accepted · ${activeTime(seconds)} active · ${accuracyText(accuracy)} accuracy`,
                null, chart(usage, true), h('p', { class: 'adm-note' }, usage.note)),
            table(['Organisation', 'Finished by people', 'Accepted', 'Rejected', 'Active time', 'Accuracy'],
                usage.by_org.map((o) => [o.name, String(o.people), String(o.accepted), String(o.rejected),
                    activeTime(o.seconds), accuracyText(o.accuracy)]), 'No work in this period.'),
        );
    };
    orgSelect.addEventListener('change', () => void load());
    main.replaceChildren(
        head('Usage', 'Work over time, by people and predictions, with active time and accuracy, per organisation.',
            orgSelect, range(days, (d) => { days = d; void load(); })),
        body,
    );
    await load();
};

/** Ask, then act on an account; resolves false when the administrator cancelled. */
async function act(user: AdminUser, action: UserActionName): Promise<boolean> {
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

const users: Render = async (main) => {
    const all = await get<AdminUser[]>('/users');
    const search = h('input', { class: 'vf-input', placeholder: 'Search name, username or email', 'aria-label': 'Search users' });
    const status = h('select', { class: 'vf-select adm-range', 'data-size': 'sm', 'aria-label': 'Status' });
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
            const actions = h('select', { class: 'vf-select adm-actions', 'data-size': 'sm', 'aria-label': `Actions for ${u.username}`, 'data-user': u.username });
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
                refreshSelect(actions);
                if (!chosen) return;
                try {
                    if (await act(u, chosen[0])) await show('users');
                } catch (error) {
                    notifyError(`Could not change ${u.username}`, error);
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
        initSelects(holder);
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
    const org = h('select', { class: 'vf-select adm-range', 'data-size': 'sm', 'aria-label': 'Workspace' });
    org.append(new Option('All workspaces', ''));
    for (const slug of [...new Set(all.map((p) => p.org))].sort()) org.append(new Option(slug, slug));
    const kind = h('select', { class: 'vf-select adm-range', 'data-size': 'sm', 'aria-label': 'Type' });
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
        notifyError(`Could not change “${title}”`, error);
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
        option.addEventListener('click', () => void save(mode, settings.signup.require_two_factor)
            .catch((error) => notifyError('Could not change the sign-up policy', error)));
        policy.append(option);
    }
    policy.append(switchRow('require-2fa', 'Require two-step sign-in',
        'Everyone sets up an authenticator before using the app; until then the API refuses their browser, API keys and tokens alike. Service accounts are exempt.',
        settings.signup.require_two_factor, (on) => save(settings.signup.mode, on)));

    const admins = people.filter((u) => u.admin);
    const candidates = h('select', { class: 'vf-select', 'aria-label': 'Account to make administrator' });
    candidates.append(new Option('Add administrator…', ''));
    for (const u of people.filter((x) => !x.admin && !x.disabled)) candidates.append(new Option(u.username, String(u.id)));
    candidates.addEventListener('change', async () => {
        const chosen = people.find((u) => String(u.id) === candidates.value);
        candidates.value = '';
        refreshSelect(candidates);
        if (!chosen) return;
        try {
            if (await act(chosen, 'make_admin')) await show('access');
        } catch (error) {
            notifyError(`Could not make ${chosen.username} an administrator`, error);
        }
    });

    const created = h('div', { 'aria-live': 'polite' });
    const name = h('input', { class: 'vf-input', placeholder: 'Token name, e.g. nightly-report', 'aria-label': 'Token name', required: true });
    const expires = h('select', { class: 'vf-select adm-range', 'aria-label': 'Expires' });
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
                    remove.addEventListener('click', () => void act(u, 'remove_admin').then(
                        (done) => (done ? show('access') : undefined),
                        (error) => notifyError(`Could not remove ${u.username} from the administrators`, error)));
                    return h('li', {}, h('b', {}, u.username), pill('admin', 'admin'), h('span', { class: 'adm-spacer' }), remove);
                })),
                candidates,
                h('p', { class: 'adm-note' }, 'At least one must remain. An organisation owner is not an administrator.'))),
        panel('Admin tokens', null,
            h('p', { class: 'adm-note' }, 'A token with the admin scope reaches this console from scripts, the Python SDK, the CLI and MCP agents. It works only while its owner is an administrator.'),
            table(['Name', 'Owner', 'Scopes', 'Last used', 'Expires', ''], tokens.map((t) => {
                const revoke = h('button', { type: 'button', class: 'vf-btn vf-btn--sm' }, 'Revoke');
                revoke.addEventListener('click', async () => {
                    if (!(await vfConfirm({ title: `Revoke ${t.name}?`, body: 'Anything using it stops working.', confirm: 'Revoke', danger: true }))) return;
                    await send('DELETE', `/tokens/${t.id}`, null).then(() => show('access'),
                        (error) => notifyError(`Could not revoke ${t.name}`, error));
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
    const channel = h('select', { class: 'vf-select adm-range', 'data-size': 'sm', 'aria-label': 'Channel' });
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

// ------------------------------------------------------------------ incidents
const SOURCES: IncidentSource[] = ['server', 'browser', 'job', 'agent'];
const now = new Date();

interface IncidentFilters { status: IncidentStatus; span: DateSpan; source: string; release: string; project: string; q: string; selected: string | null }
const filters: IncidentFilters = {
    status: 'open',
    span: { from: new Date(now.getFullYear(), now.getMonth(), now.getDate() - 13), to: new Date(now.getFullYear(), now.getMonth(), now.getDate()) },
    source: '', release: '', project: '', q: '', selected: null,
};

/** A small button that opens a list of choices below it. */
function choice(label: string, options: Array<[string, string]>, value: string, pick: (value: string) => void): HTMLElement {
    const current = options.find(([v]) => v === value)?.[1] ?? options[0][1];
    const button = h('button', { type: 'button', class: 'vf-btn vf-btn--sm', 'aria-haspopup': 'menu', 'aria-expanded': 'false' },
        label ? `${label}: ${current}` : current, h('i', { class: 'fa-solid fa-chevron-down inc-caret', 'aria-hidden': 'true' }));
    const list = h('div', { class: 'vf-popover__panel inc-menu', role: 'menu', 'aria-label': label || current, hidden: true });
    const root = h('div', { class: 'vf-popover' }, button, list);
    const close = initPopover(root);
    for (const [v, text] of options) {
        const item = h('button', { type: 'button', role: 'menuitemradio', 'aria-checked': String(v === value), class: `inc-menu__item${v === value ? ' is-on' : ''}` },
            text, v === value ? h('i', { class: 'fa-solid fa-check', 'aria-hidden': 'true' }) : null);
        item.addEventListener('click', () => { close(); pick(v); });
        list.append(item);
    }
    return root;
}

function copyButton(text: string, label: string, value: string): HTMLButtonElement {
    const button = h('button', { type: 'button', class: 'inc-ref', 'aria-label': `Copy ${label}: ${text}` },
        text, h('i', { class: 'fa-regular fa-copy', 'aria-hidden': 'true' }));
    button.addEventListener('click', () => void navigator.clipboard.writeText(value).then(() => {
        button.classList.add('is-copied');
        window.setTimeout(() => button.classList.remove('is-copied'), 1500);
    }));
    return button;
}

const sourceChip = (source: IncidentSource): HTMLElement => pill(source, source);

function spark(daily: number[]): HTMLElement {
    const top = Math.max(1, ...daily);
    const total = daily.reduce((sum, n) => sum + n, 0);
    const bars = h('span', { class: 'inc-spark', role: 'img', 'aria-label': `${plural(total, 'event')} in 14 days` });
    for (const n of daily) {
        const bar = h('i', {});
        bar.style.height = `${Math.max(n ? 8 : 0, (100 * n) / top)}%`;
        bars.append(bar);
    }
    return bars;
}

/** The traceback with VisioFirm's own frames brought forward and the rest dimmed. */
function tracebackBlock(text: string): HTMLElement {
    const pre = h('pre', { class: 'inc-tb', tabindex: '0', 'aria-label': 'Traceback' });
    const lines = text.trimEnd().split('\n');
    lines.forEach((line, index) => {
        const file = /^\s*File "([^"]+)"/.exec(line);
        const css = index === lines.length - 1 ? 'hl' : file ? (file[1].includes('visiofirm/') ? 'own' : 'dim') : /^Traceback|^\s*\^+\s*$/.test(line) ? 'dim' : '';
        pre.append(css ? h('span', { class: css }, line) : line, '\n');
    });
    return pre;
}

function eventPanel(event: IncidentEvent): HTMLElement {
    const timing = event.duration_ms !== null ? ` · ${(event.duration_ms / 1000).toFixed(2)} s` : '';
    const channel = typeof event.context.channel === 'string' ? event.context.channel : null;
    const job = typeof event.context.job_id === 'string' ? `job ${String(event.context.kind ?? '')} ${event.context.job_id}` : null;
    const tool = typeof event.context.tool === 'string' ? `tool ${event.context.tool}` : null;
    const rows: Array<[string, string | Node]> = [
        ['Request', event.request_id ? h('span', {}, copyButton(`req ${event.request_id.slice(0, 8)}`, 'request id', event.request_id), timing) : `–${timing}`],
        ['Who', [event.username ?? 'nobody signed in', channel].filter(Boolean).join(' · ')],
        ['Where', [event.method, event.route].filter(Boolean).join(' ') || '–'],
        ['Project', event.project ?? '–'],
    ];
    if (job || tool) rows.push(['Ran', (job ?? tool) as string]);
    rows.push(['Server', typeof event.context.server === 'string' ? `${event.release} · ${event.context.server}` : event.release]);
    if (event.trace_id) {
        rows.push(['Trace', event.trace_url
            ? h('a', { href: event.trace_url, target: '_blank', rel: 'noreferrer', class: 'inc-link' }, `OpenTelemetry trace ${event.trace_id.slice(0, 8)}… ↗`)
            : copyButton(`trace ${event.trace_id.slice(0, 8)}`, 'trace id', event.trace_id)]);
    }
    const crumbs = event.breadcrumbs.length
        ? h('ul', { class: 'inc-crumbs' }, ...event.breadcrumbs.map((c) => {
            const bad = c.status !== null && c.status >= 500;
            const detail = c.kind === 'api' ? [c.status !== null ? ` ${c.status}` : '', c.ms !== null ? ` · ${c.ms} ms` : ''].join('') : '';
            return h('li', {}, h('time', { datetime: c.ts }, new Date(c.ts).toLocaleTimeString()),
                h('span', { class: bad ? 'bad' : '' }, c.kind === 'api' ? h('code', {}, c.message) : c.message, detail));
        }))
        : h('p', { class: 'adm-note' }, 'No breadcrumbs: the browser did not report what led to it.');
    return panel('Latest event', null, kv(rows), h('h3', { class: 'inc-sub' }, 'Breadcrumbs'), crumbs);
}

function setBadge(open: number): void {
    const badge = document.getElementById('incidents-badge');
    if (!badge) return;
    badge.textContent = String(open);
    badge.setAttribute('aria-label', `${open} open`);
    badge.hidden = !open;
}

async function detailPane(aside: HTMLElement, id: string, refresh: () => Promise<void>): Promise<void> {
    const found = await get<IncidentDetail>(`/incidents/${id}`);
    const feedback = h('div', { 'aria-live': 'polite' });
    const act = (status: IncidentStatus) => async (): Promise<void> => {
        try {
            await send('PATCH', `/incidents/${id}`, { status });
            await refresh();
        } catch (error) {
            notifyError('Could not change the incident', error, { retry: () => void act(status)() });
        }
    };
    const primary = found.status === 'open'
        ? h('button', { type: 'button', class: 'vf-btn vf-btn--primary', 'data-action': 'resolved' }, h('i', { class: 'fa-solid fa-check', 'aria-hidden': 'true' }), 'Resolve')
        : h('button', { type: 'button', class: 'vf-btn vf-btn--primary', 'data-action': 'open' }, h('i', { class: 'fa-solid fa-rotate-left', 'aria-hidden': 'true' }), 'Reopen');
    primary.addEventListener('click', act(found.status === 'open' ? 'resolved' : 'open'));
    const ignore = h('button', { type: 'button', class: 'vf-btn', 'data-action': 'ignored', disabled: found.status === 'ignored' }, 'Ignore');
    ignore.addEventListener('click', act('ignored'));
    const github = h('button', { type: 'button', class: 'vf-btn', 'data-action': 'github' }, h('i', { class: 'fa-regular fa-copy', 'aria-hidden': 'true' }), 'Copy as GitHub issue');
    github.addEventListener('click', async () => {
        try {
            const issue = await get<GithubIssue>(`/incidents/${id}/github-issue`);
            await navigator.clipboard.writeText(`${issue.title}\n\n${issue.body}`);
            feedback.replaceChildren(h('p', { class: 'vf-flash vf-flash-ok' }, 'Copied, redacted. ',
                h('a', { href: issue.url, target: '_blank', rel: 'noreferrer' }, 'Open a new issue on GitHub ↗')));
        } catch (error) {
            notifyError('Could not copy the issue', error);
        }
    });
    const people = `${found.people} ${found.people === 1 ? 'person' : 'people'}`;
    aside.replaceChildren(
        h('section', { class: 'adm-panel' },
            h('div', { class: 'inc-tags' }, sourceChip(found.source),
                pill(found.status, found.status === 'open' ? 'bad' : found.status === 'resolved' ? 'ok' : ''), pill(found.release),
                h('span', { class: 'adm-spacer' }), copyButton(`inc ${found.id.slice(0, 4)}`, 'incident id', found.id)),
            h('h2', { class: 'inc-title-big' }, `${found.title}: ${found.message}`),
            h('p', { class: 'adm-note inc-where' }, found.culprit, ' · ', h('b', {}, plural(found.count, 'event')), ` · ${people}`,
                ` · first ${ago(found.first_seen)}, last ${ago(found.last_seen)}`)),
        found.latest?.traceback
            ? panel(`Traceback · latest event${found.latest.request_id ? ` · req ${found.latest.request_id.slice(0, 8)}` : ''}`, null,
                tracebackBlock(found.latest.traceback))
            : '',
        found.latest ? eventPanel(found.latest) : '',
        h('div', { class: 'inc-acts' }, primary, ignore, github),
        feedback,
        h('p', { class: 'inc-muted' }, '"Copy as GitHub issue" strips tokens, e-mails, file paths under the cache folder and image names. Resolved incidents reopen when they happen again on a newer release.'),
    );
}

const incidentsSection: Render = async (main) => {
    const [summary, retention] = await Promise.all([get<IncidentSummary>('/incidents/summary'), get<IncidentSettings>('/incidents/settings')]);
    const k = summary.kpis;
    setBadge(k.open);
    // The API takes the start; an incident first seen after the span's last day is left out here.
    const { to } = filters.span;
    const until = new Date(to.getFullYear(), to.getMonth(), to.getDate() + 1).getTime();
    const list = (await get<Incident[]>('/incidents', {
        status: filters.status, since: filters.span.from.toISOString(), source: filters.source || null,
        release: filters.release || null, project: filters.project || null, q: filters.q.trim() || null,
    })).filter((incident) => new Date(incident.first_seen).getTime() < until);
    const change = k.events_24h - k.events_prev_24h;
    const rate = k.requests_24h ? `${((100 * k.server_errors_24h) / k.requests_24h).toFixed(2)}%` : '–';
    const redraw = (): void => { void show('incidents'); };

    const segmented = h('div', { class: 'vb-segmented', role: 'group', 'aria-label': 'Status' });
    for (const [value, text] of [['open', 'Open'], ['resolved', 'Resolved'], ['ignored', 'Ignored']] as Array<[IncidentStatus, string]>) {
        const button = h('button', { type: 'button', class: filters.status === value ? 'is-active' : '', 'aria-pressed': String(filters.status === value), 'data-status': value },
            `${text} `, h('span', { 'data-count': '' }, String(summary.by_status[value])));
        button.addEventListener('click', () => { filters.status = value; filters.selected = null; redraw(); });
        segmented.append(button);
    }
    const search = h('input', { class: 'vf-input inc-search', type: 'search', placeholder: 'Search message, route, request id…', 'aria-label': 'Search incidents', value: filters.q });
    let timer = 0;
    search.addEventListener('input', () => {
        window.clearTimeout(timer);
        timer = window.setTimeout(() => { filters.q = search.value; redraw(); }, 300);
    });

    const rows = h('tbody', {});
    const aside = h('aside', { class: 'inc-detail', 'aria-label': 'Incident' });
    const select = async (id: string): Promise<void> => {
        filters.selected = id;
        rows.querySelectorAll('tr').forEach((tr) => tr.classList.toggle('is-sel', tr.dataset.id === id));
        await detailPane(aside, id, async () => { await show('incidents'); });
    };
    for (const incident of list) {
        const open = h('button', { type: 'button', class: 'inc-title' }, h('b', {}, incident.source === 'server' ? incident.title : `${incident.title} (${incident.source})`),
            h('small', {}, `${incident.message} · ${incident.culprit}`));
        open.addEventListener('click', () => void select(incident.id));
        rows.append(h('tr', { 'data-id': incident.id },
            h('td', {}, open), h('td', {}, sourceChip(incident.source)), h('td', { class: 'inc-num' }, String(incident.count)),
            h('td', {}, spark(incident.daily)), h('td', { class: 'inc-num' }, String(incident.people)),
            h('td', { class: 'inc-when' }, ago(incident.last_seen), h('small', {}, `first ${ago(incident.first_seen)}`))));
    }
    if (!list.length) {
        rows.append(h('tr', {}, h('td', { colspan: '6', class: 'adm-empty' },
            filters.status === 'open' ? 'No open incident in this period. Unexpected errors land here as they happen.' : `No ${filters.status} incident in this period.`)));
        aside.append(panel('Incident', null, h('p', { class: 'adm-empty' }, 'Pick an incident to see its traceback, its latest event and what led to it.')));
    }

    const retentionForm = h('form', { class: 'inc-retention' },
        h('label', {}, 'Keep for', h('input', { name: 'retention_days', 'data-stepper': 'sm', inputmode: 'numeric', min: '1', max: '3650', value: String(retention.retention_days), 'aria-label': 'Days to keep incidents' }), 'days'),
        h('label', {}, 'Keep', h('input', { name: 'max_events', 'data-stepper': 'sm', inputmode: 'numeric', min: '1', max: '1000', value: String(retention.max_events), 'aria-label': 'Events kept per incident' }), 'events each'),
        h('button', { type: 'submit', class: 'vf-btn vf-btn--sm vf-btn--primary' }, 'Save'));
    const retentionNote = h('span', { class: 'inc-muted', 'aria-live': 'polite' });
    retentionForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        const data = new FormData(retentionForm);
        try {
            await send('PUT', '/incidents/settings', { retention_days: Number(data.get('retention_days')), max_events: Number(data.get('max_events')) });
            retentionNote.textContent = 'Saved.';
        } catch (error) {
            retentionNote.textContent = errorText(error);
        }
    });
    const exporters = [summary.exporters.sentry ? 'Sentry' : '', summary.exporters.opentelemetry ? 'OpenTelemetry' : ''].filter(Boolean);

    main.replaceChildren(
        head('Incidents', 'Every unexpected error, from the server, background jobs, agents and people\'s browsers, grouped by where it happens. Expected refusals (403, 404, 409…) are not incidents.',
            dateRange({ label: 'Period', value: filters.span, onChange: (span) => { filters.span = span; redraw(); } }),
            h('span', { class: `inc-exporters${exporters.length ? ' is-on' : ''}` }, h('i', { class: 'fa-solid fa-satellite-dish', 'aria-hidden': 'true' }),
                exporters.length ? `${exporters.join(' and ')}: on` : 'Kept on this server')),
        h('div', { class: 'adm-kpis' },
            tile('Open', String(k.open), k.new_today ? `${k.new_today} new today` : 'none new today'),
            tile('Events, 24 h', compact(k.events_24h), change ? `${change > 0 ? '↑' : '↓'} ${Math.abs(change)} from yesterday` : 'same as yesterday'),
            tile('People affected', String(k.people_24h), `of ${k.active_users} active`),
            tile('Browser errors', compact(k.browser_events_24h), plural(k.browser_groups, 'group')),
            tile('Failed jobs', compact(k.job_events_24h), plural(k.job_groups, 'group')),
            tile('Error rate', rate, `of ${compact(k.requests_24h)} requests`)),
        h('div', { class: 'inc-filters' }, segmented, search,
            choice('Source', [['', 'all'], ...SOURCES.map((s): [string, string] => [s, s])], filters.source, (v) => { filters.source = v; redraw(); }),
            choice('Release', [['', 'any'], ...summary.releases.map((r): [string, string] => [r, r])], filters.release, (v) => { filters.release = v; redraw(); }),
            choice('Project', [['', 'any'], ...summary.projects.map((p): [string, string] => [p, p])], filters.project, (v) => { filters.project = v; redraw(); })),
        h('div', { class: 'inc' },
            h('div', { class: 'adm-panel adm-table inc-list' }, h('table', { class: 'inc-tbl' },
                h('thead', {}, h('tr', {}, ...['Incident', 'Source', 'Events', '14 days', 'People', 'Last seen'].map((x) => h('th', {}, x)))), rows)),
            aside),
        h('div', { class: 'inc-foot' }, retentionForm, retentionNote, h('span', { class: 'adm-spacer' }),
            h('a', { class: 'vf-btn vf-btn--sm', href: '/api/v1/admin/support-bundle', download: '' },
                h('i', { class: 'fa-solid fa-file-zipper', 'aria-hidden': 'true' }), 'Support bundle')),
    );
    const chosen = list.find((i) => i.id === filters.selected) ?? list[0];
    if (chosen) await select(chosen.id);
    if (filters.q) {
        search.focus();
        search.setSelectionRange(search.value.length, search.value.length);
    }
};

const webhooksSection: Render = async (main) => {
    const orgs = await get<AdminOrg[]>('/orgs');
    if (!orgs.length) {
        main.replaceChildren(
            head('Webhooks', 'Organisation-wide subscriptions: every documented event is POSTed to each enabled receiver, signed with HMAC-SHA256.'),
            h('p', { class: 'adm-empty' }, 'No organisation yet.'),
        );
        return;
    }
    const org = h('select', { class: 'vf-select adm-range', 'aria-label': 'Organisation' },
        ...orgs.map((item) => new Option(item.name, item.slug)));
    const holder = h('div', {});
    const draw = async (): Promise<void> => {
        await mountWebhooks(holder, { scope: 'org', org: org.value, writer: true });
    };
    org.addEventListener('change', () => void draw());
    main.replaceChildren(
        head('Webhooks', 'Organisation-wide subscriptions: every documented event of the organisation’s projects is POSTed to each enabled receiver, signed with HMAC-SHA256 in X-VisioFirm-Signature. Project-scoped subscriptions live in that project’s settings.'),
        h('div', { class: 'adm-toolbar' }, h('label', { class: 'adm-range' }, 'Organisation', org)),
        holder,
    );
    await draw();
};

const SECTIONS: Record<string, Render> = {
    overview, usage: usageSection, users, orgs: orgsSection, projects: projectsSection, access, agents, system,
    incidents: incidentsSection, webhooks: webhooksSection, audit,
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
    const title = h('h1', { class: 'sr-only' }, 'Admin console');
    if (!main.hasChildNodes()) main.append(title, h('p', { class: 'vf-muted adm-loading' }, 'Loading…'));
    try {
        await render(main);
        initSelects(main);
        initSteppers(main);
    } catch (error) {
        main.replaceChildren(title, h('p', { class: 'vf-flash vf-flash-error' }, `Could not load this section: ${errorText(error)}`));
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
