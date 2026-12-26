/** The whole install at a glance. */
import { timeZone } from '../core/days.js';
import { formatBytes, h } from '../core/dom.js';
import { chart, shares } from './charts.js';
import { ago, compact } from './format.js';
import { head, kv, panel, range, tile, typeName } from './parts.js';
import { period } from './period.js';
import { get, show, type Section } from './requests.js';
import type { Overview } from './types.js';

export const overview: Section = async (main) => {
    const data = await get<Overview>('/overview', { days: period.days, tz: timeZone });
    const k = data.kpis;
    const live = data.live;
    const running = live.jobs.filter((j) => j.state === 'running').length;
    main.replaceChildren(
        head('Overview', `The whole install at a glance, last ${period.days} days.`, range(period.days, (days) => {
            period.days = days;
            void show('overview');
        })),
        h('div', { class: 'adm-kpis' },
            tile('Users', String(k.users), k.disabled_users ? `${k.disabled_users} disabled` : 'none disabled', 'users'),
            tile('Active, 7 days', String(k.active_users), k.users ? `${Math.round((100 * k.active_users) / k.users)}% of users` : '', 'users'),
            tile('Workspaces', String(k.organisations), 'shared workspaces', 'orgs'),
            tile('Projects', String(k.projects), `${k.archived_projects} archived`, 'projects'),
            tile('Annotations', compact(k.annotations), `${compact(k.pending_predictions)} suggestions waiting`, 'usage'),
            tile('Storage', formatBytes(k.storage_bytes), `${formatBytes(k.free_bytes)} free on disk`, 'system'),
            tile('Open incidents', String(k.open_incidents), k.open_incidents ? 'unexpected errors to review' : 'nothing to review', 'incidents')),
        h('div', { class: 'adm-row' },
            panel('Work per day', ['usage', 'By workspace'], chart(data.usage)),
            panel('Needs attention', ['access', 'Access & sign-up'],
                data.attention.length
                    ? h('div', {}, ...data.attention.map((text) => h('p', { class: 'adm-alert' }, text)))
                    : h('p', { class: 'adm-empty' }, 'Nothing needs attention.'))),
        h('div', { class: 'adm-row3' },
            panel('Storage by workspace', ['system', 'Details'], ...shares(data.storage_by_org)),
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
