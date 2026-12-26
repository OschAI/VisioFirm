/** The assistant and external agents, install-wide. */
import { h } from '../core/dom.js';
import { ago } from './format.js';
import { head, kv, panel, switchRow } from './parts.js';
import { get, send, type Section } from './requests.js';
import type { Live, Settings } from './types.js';

export const agents: Section = async (main) => {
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
