/** The audit log. */
import { flashRetry, h } from '../core/dom.js';
import { latest } from '../core/latest.js';
import { loadingLine } from '../ui/listState.js';
import { ago } from './format.js';
import { head, picker, pill, searchField, table } from './parts.js';
import { get, type Section } from './requests.js';
import type { AuditEntry } from './types.js';

const CHANNELS = [['', 'Any channel'], ['web', 'Web'], ['api', 'API / SDK'], ['cli', 'CLI'], ['mcp', 'MCP agent'], ['agent', 'Assistant'], ['system', 'System']] as const;

function auditRow({ ts, username, channel, action, target }: AuditEntry): Array<string | Node> {
    const via = channel === 'api' ? 'API / SDK' : channel === 'mcp' ? 'MCP agent' : channel; // already "agent" for the in-app assistant
    return [
        h('time', { datetime: ts, 'data-tip': new Date(ts).toLocaleString() }, ago(ts)),
        username ?? '–',
        pill(via, channel === 'mcp' || channel === 'agent' ? 'agent' : ''),
        action,
        target ?? '',
    ];
}

export const audit: Section = async (main) => {
    const holder = h('div', {});
    const loads = latest();
    const load = async (): Promise<void> => {
        const isLatest = loads.begin();
        if (!holder.childElementCount) holder.replaceChildren(loadingLine('the audit log'));
        try {
            const entries = await get<AuditEntry[]>('/audit', { q: search.value.trim() || null, channel: channel.value || null, limit: 300 });
            if (isLatest()) holder.replaceChildren(table(['When', 'Who', 'Via', 'Action', 'Target'], entries.map(auditRow),
                search.value.trim() || channel.value ? 'No entry matches.' : 'Nothing recorded yet.'));
        } catch (error) {
            if (isLatest()) flashRetry(holder, 'Could not load the audit log', error, () => void load());
        }
    };
    const search = searchField('Filter by user, action or target', 'Filter the audit log', () => void load(), 250);
    const channel = picker('Channel', CHANNELS, () => void load());
    main.replaceChildren(
        head('Audit log', 'Invitations, members, sign-ups, accounts, administrators, tokens, policy and projects moved or deleted: who did it, and through which channel.'),
        h('div', { class: 'adm-toolbar' }, search, channel), holder);
    await load();
};
