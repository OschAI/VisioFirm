/** The incidents: every unexpected error, grouped by where it happens, with the one picked beside the list. */
import { byId, errorText, h, initPopover, plural, queryAll } from '../core/dom.js';
import { dateRange, type DateSpan } from '../ui/dateRange.js';
import { whileBusy } from '../ui/busy.js';
import { notifyError } from '../ui/tray.js';
import { ago, compact } from './format.js';
import { showIncident } from './incidentDetail.js';
import { head, panel, pill, tile } from './parts.js';
import { get, send, show, type Section } from './requests.js';
import type { Incident, IncidentSettings, IncidentSource, IncidentStatus, IncidentSummary } from './types.js';

const SOURCES: readonly IncidentSource[] = ['server', 'browser', 'job', 'agent'];
const STATUSES: ReadonlyArray<readonly [IncidentStatus, string]> = [['open', 'Open'], ['resolved', 'Resolved'], ['ignored', 'Ignored']];
const SEARCH_DELAY_MS = 300;

interface IncidentFilters { status: IncidentStatus; span: DateSpan; source: string; release: string; project: string; q: string; selected: string | null }
const now = new Date();
/** What the list is narrowed to, kept while the console is open. */
const filters: IncidentFilters = {
    status: 'open',
    span: { from: new Date(now.getFullYear(), now.getMonth(), now.getDate() - 13), to: new Date(now.getFullYear(), now.getMonth(), now.getDate()) },
    source: '', release: '', project: '', q: '', selected: null,
};
/** Narrow the list to something else, and draw it. */
function narrow(change: Partial<IncidentFilters>): void {
    Object.assign(filters, change);
    void show('incidents');
}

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

/** The open incidents, in the console's menu. */
function setBadge(open: number): void {
    const badge = byId('incidents-badge');
    if (!badge) return;
    badge.textContent = String(open);
    badge.setAttribute('aria-label', `${open} open`);
    badge.hidden = !open;
}

async function readList(): Promise<Incident[]> {
    // The API takes the start; an incident first seen after the span's last day is left out here.
    const { from, to } = filters.span;
    const until = new Date(to.getFullYear(), to.getMonth(), to.getDate() + 1).getTime();
    const found = await get<Incident[]>('/incidents', {
        status: filters.status, since: from.toISOString(), source: filters.source || null,
        release: filters.release || null, project: filters.project || null, q: filters.q.trim() || null,
    });
    return found.filter((incident) => new Date(incident.first_seen).getTime() < until);
}

let searchTimer = 0;
function searchField(): HTMLInputElement {
    const search = h('input', {
        class: 'vf-input inc-search', type: 'search', placeholder: 'Search message, route, request id…', 'aria-label': 'Search incidents', value: filters.q,
    });
    search.addEventListener('input', () => {
        // Kept at once: the section may be drawn again before the search is.
        filters.q = search.value;
        window.clearTimeout(searchTimer);
        searchTimer = window.setTimeout(() => {
            if (search.isConnected || byId('admin-main')?.querySelector('.inc-search')) void show('incidents');
        }, SEARCH_DELAY_MS);
    });
    return search;
}

function filterBar({ by_status: counts, releases, projects }: IncidentSummary, search: HTMLInputElement): HTMLElement {
    const segments = STATUSES.map(([value, text]) => h('button', {
        type: 'button', class: filters.status === value ? 'is-active' : '', 'aria-pressed': String(filters.status === value), 'data-status': value,
        onclick: () => narrow({ status: value, selected: null }),
    }, `${text} `, h('span', { 'data-count': '' }, String(counts[value]))));
    const same = (values: readonly string[]) => values.map((value): [string, string] => [value, value]);
    return h('div', { class: 'inc-filters' },
        h('div', { class: 'vb-segmented', role: 'group', 'aria-label': 'Status' }, ...segments), search,
        choice('Source', [['', 'all'], ...same(SOURCES)], filters.source, (source) => narrow({ source })),
        choice('Release', [['', 'any'], ...same(releases)], filters.release, (release) => narrow({ release })),
        choice('Project', [['', 'any'], ...same(projects)], filters.project, (project) => narrow({ project })));
}

/** The list, and the incident picked in it beside it. */
function listAndDetail(list: Incident[]): HTMLElement {
    const aside = h('aside', { class: 'inc-detail', 'aria-label': 'Incident' });
    let picked: string | null = null;
    const select = async (id: string): Promise<void> => {
        // In view or on its way: read again, it would wipe the note under it.
        if (picked === id) return;
        picked = id;
        filters.selected = id;
        queryAll('tr', rows).forEach((tr) => tr.classList.toggle('is-sel', tr.dataset.id === id));
        try {
            await showIncident(aside, id);
        } catch (error) {
            if (picked === id) picked = null;
            notifyError('Could not load the incident', error, { retry: () => void select(id) });
        }
    };
    const rows = h('tbody', {}, ...list.map((incident) => h('tr', { 'data-id': incident.id },
        h('td', {}, h('button', { type: 'button', class: 'inc-title', onclick: () => void select(incident.id) },
            h('b', {}, incident.source === 'server' ? incident.title : `${incident.title} (${incident.source})`),
            h('small', {}, `${incident.message} · ${incident.culprit}`))),
        h('td', {}, pill(incident.source, incident.source)), h('td', { class: 'inc-num' }, String(incident.count)),
        h('td', {}, spark(incident.daily)), h('td', { class: 'inc-num' }, String(incident.people)),
        h('td', { class: 'inc-when' }, ago(incident.last_seen), h('small', {}, `first ${ago(incident.first_seen)}`)))));
    if (!list.length) {
        rows.append(h('tr', {}, h('td', { colspan: '6', class: 'adm-empty' },
            filters.status === 'open' ? 'No open incident in this period. Unexpected errors land here as they happen.' : `No ${filters.status} incident in this period.`)));
        aside.append(panel('Incident', null, h('p', { class: 'adm-empty' }, 'Pick an incident to see its traceback, its latest event and what led to it.')));
    }
    const chosen = list.find(({ id }) => id === filters.selected) ?? list[0];
    // The list is there to use while its first incident loads.
    if (chosen) void select(chosen.id);
    return h('div', { class: 'inc' },
        h('div', { class: 'adm-panel adm-table inc-list', role: 'region', tabindex: '0', 'aria-label': 'Incidents' }, h('table', { class: 'inc-tbl' },
            h('thead', {}, h('tr', {}, ...['Incident', 'Source', 'Events', '14 days', 'People', 'Last seen'].map((x) => h('th', {}, x)))), rows)),
        aside);
}

/** How long incidents are kept, and the support bundle. */
function footer(kept: IncidentSettings): HTMLElement {
    const number = (name: string, max: string, value: number, label: string) => h('input', {
        name, 'data-stepper': 'sm', inputmode: 'numeric', min: '1', max, value: String(value), 'aria-label': label,
    });
    const save = h('button', { type: 'submit', class: 'vf-btn vf-btn--sm vf-btn--primary' }, 'Save');
    const form = h('form', { class: 'inc-retention' },
        h('label', {}, 'Keep for', number('retention_days', '3650', kept.retention_days, 'Days to keep incidents'), 'days'),
        h('label', {}, 'Keep', number('max_events', '1000', kept.max_events, 'Events kept per incident'), 'events each'),
        save);
    const note = h('span', { class: 'inc-muted', 'aria-live': 'polite' });
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        const data = new FormData(form);
        void whileBusy(save, async () => {
            try {
                await send('PUT', '/incidents/settings', { retention_days: Number(data.get('retention_days')), max_events: Number(data.get('max_events')) });
                note.textContent = 'Saved.';
            } catch (error) {
                note.textContent = errorText(error);
            }
        });
    });
    return h('div', { class: 'inc-foot' }, form, note, h('span', { class: 'adm-spacer' }),
        h('a', { class: 'vf-btn vf-btn--sm', href: '/api/v1/admin/support-bundle', download: '' },
            h('i', { class: 'fa-solid fa-file-zipper', 'aria-hidden': 'true' }), 'Support bundle'));
}

function tiles({ kpis: k }: IncidentSummary): HTMLElement {
    const change = k.events_24h - k.events_prev_24h;
    return h('div', { class: 'adm-kpis' },
        tile('Open', String(k.open), k.new_today ? `${k.new_today} new today` : 'none new today'),
        tile('Events, 24 h', compact(k.events_24h), change ? `${change > 0 ? '↑' : '↓'} ${Math.abs(change)} from yesterday` : 'same as yesterday'),
        tile('People affected', String(k.people_24h), `of ${k.active_users} active`),
        tile('Browser errors', compact(k.browser_events_24h), plural(k.browser_groups, 'group')),
        tile('Failed jobs', compact(k.job_events_24h), plural(k.job_groups, 'group')),
        tile('Error rate', k.requests_24h ? `${((100 * k.server_errors_24h) / k.requests_24h).toFixed(2)}%` : '–', `of ${compact(k.requests_24h)} requests`));
}

export const incidents: Section = async (main) => {
    const [summary, kept, list] = await Promise.all([
        get<IncidentSummary>('/incidents/summary'), get<IncidentSettings>('/incidents/settings'), readList(),
    ]);
    setBadge(summary.kpis.open);
    const exporters = [summary.exporters.sentry ? 'Sentry' : '', summary.exporters.opentelemetry ? 'OpenTelemetry' : ''].filter(Boolean);
    const typing = document.activeElement?.matches('.inc-search') ?? false;
    const search = searchField();
    main.replaceChildren(
        head('Incidents', 'Every unexpected error, from the server, background jobs, agents and people\'s browsers, grouped by where it happens. Expected refusals (403, 404, 409…) are not incidents.',
            dateRange({ label: 'Period', value: filters.span, onChange: (span) => narrow({ span }) }),
            h('span', { class: `inc-exporters${exporters.length ? ' is-on' : ''}` }, h('i', { class: 'fa-solid fa-satellite-dish', 'aria-hidden': 'true' }),
                exporters.length ? `${exporters.join(' and ')}: on` : 'Kept on this server')),
        tiles(summary),
        filterBar(summary, search),
        listAndDetail(list),
        footer(kept),
    );
    // Drawn again by what is typed in the search: the typing goes on in the new one.
    if (typing) {
        search.focus();
        search.setSelectionRange(search.value.length, search.value.length);
    }
};
