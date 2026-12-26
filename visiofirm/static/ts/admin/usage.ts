/** Work over time, per organisation. */
import { timeZone } from '../core/days.js';
import { flashRetry, h, plural } from '../core/dom.js';
import { latest } from '../core/latest.js';
import { chart } from './charts.js';
import { accuracyText, activeTime } from './format.js';
import { head, panel, picker, range, table } from './parts.js';
import { period } from './period.js';
import { get, type Section } from './requests.js';
import type { AdminOrg, Usage, UsageDay } from './types.js';

function report(usage: Usage): HTMLElement[] {
    const sum = (key: 'people' | 'accepted' | 'rejected' | 'seconds'): number =>
        usage.series.reduce((total, day: UsageDay) => total + day[key], 0);
    const accepted = sum('accepted');
    const decided = accepted + sum('rejected');
    return [
        panel(`Work per day · ${plural(sum('people'), 'item')} by people, ${accepted} accepted · ${activeTime(sum('seconds'))} active`
            + ` · ${accuracyText(decided ? accepted / decided : null)} accuracy`,
        null, chart(usage, true), h('p', { class: 'adm-note' }, usage.note)),
        table(['Workspace', 'Finished by people', 'Accepted', 'Rejected', 'Active time', 'Accuracy'],
            usage.by_org.map((o) => [o.name, String(o.people), String(o.accepted), String(o.rejected),
                activeTime(o.seconds), accuracyText(o.accuracy)]), 'No work in this period.'),
    ];
}

export const usage: Section = async (main) => {
    const orgs = await get<AdminOrg[]>('/orgs', { include_bytes: 'false' });
    const body = h('div', {});
    const loads = latest();
    const load = async (): Promise<void> => {
        const isLatest = loads.begin();
        try {
            const found = await get<Usage>('/usage', { days: period.days, tz: timeZone, org: org.value || null });
            if (isLatest()) body.replaceChildren(...report(found));
        } catch (error) {
            if (isLatest()) flashRetry(body, 'Could not load the usage', error, () => void load());
        }
    };
    const org = picker('Workspace', [['', 'All workspaces'],
        ...orgs.map((one) => [one.slug, one.personal ? `${one.name} (personal)` : one.name] as const)], () => void load());
    main.replaceChildren(
        head('Usage', 'Work over time, by people and suggestions, with active time and accuracy, per workspace.', org,
            range(period.days, (days) => {
                period.days = days;
                void load();
            })),
        body);
    await load();
};
