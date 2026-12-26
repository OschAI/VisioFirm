import { api } from '../core/api.js';
import { receiveFile, saveFile } from '../core/files.js';
import { dayIso, timeZone } from '../core/days.js';
import { flashRetry, h, readConfig, requireId } from '../core/dom.js';
import { dateRange, type DateSpan } from '../ui/dateRange.js';
import { latest } from '../core/latest.js';
import { whileBusy } from '../ui/busy.js';
import { notifyError } from '../ui/tray.js';
import type { DayAnalytics, PersonAnalytics, ProjectAnalytics } from '../core/types.js';

/** The project Analytics page: the People and By day tables, the range picker and CSV export. */

interface AnalyticsConfig {
    projectName: string;
    projectTitle: string;
    userId: number;
}

const config = readConfig<AnalyticsConfig>('app-config');

function duration(seconds: number): string {
    if (!seconds) return '–';
    if (seconds < 60) return `${Math.round(seconds)} s`;
    const minutes = Math.floor(seconds / 60);
    const rest = Math.round(seconds % 60);
    if (minutes < 60) return rest ? `${minutes} min ${rest} s` : `${minutes} min`;
    const hours = Math.floor(minutes / 60);
    return `${hours} h ${minutes % 60} min`;
}

function percent(value: number | null): string {
    return value === null ? '–' : `${Math.round(value * 100)}%`;
}

function score(value: number | null): string {
    return value === null ? '–' : value.toFixed(2);
}

function kpi(label: string, value: string, note: string): HTMLElement {
    return h('div', { class: 'an-kpi' },
        h('span', { class: 'an-kpi__label' }, label),
        h('strong', { class: 'an-kpi__value' }, value),
        h('span', { class: 'an-kpi__note' }, note));
}

function renderSummary(data: ProjectAnalytics): void {
    const totals = data.totals;
    requireId('an-summary').replaceChildren(
        kpi('Images worked on', totals.annotated_images.toLocaleString(), `of ${totals.images.toLocaleString()} in the project`),
        kpi('Objects', totals.objects.toLocaleString(), 'human annotations'),
        kpi('Active time', duration(totals.time_seconds), totals.time_seconds ? `${Math.round(totals.time_seconds).toLocaleString()} s total` : 'no time reported yet'),
        kpi('Time per image', totals.time_per_image === null ? '–' : duration(totals.time_per_image), 'active time per annotated image'),
        kpi('Suggestion accept rate', percent(totals.accept_rate),
            `${totals.predictions_accepted.toLocaleString()} accepted · ${totals.predictions_rejected.toLocaleString()} rejected`),
        kpi('Agreement', score(totals.agreement), 'mean image agreement'),
    );
}

function renderPeople(people: PersonAnalytics[]): void {
    const body = requireId('an-people-body');
    if (!people.length) {
        body.replaceChildren(h('tr', {}, h('td', { colspan: '10', class: 'an-empty' }, 'No activity in this period.')));
        return;
    }
    body.replaceChildren(...people.map((person) => h('tr', { 'data-user': person.username },
        h('th', { scope: 'row' },
            h('span', { class: 'an-person' },
                h('span', { class: 'an-initials', 'aria-hidden': 'true' }, person.initials ?? person.username.slice(0, 2).toUpperCase()),
                h('span', {}, person.name || person.username,
                    person.username !== person.name ? h('small', { class: 'an-username' }, `@${person.username}`) : null))),
        h('td', {}, person.images.toLocaleString()),
        h('td', {}, person.objects.toLocaleString()),
        h('td', {}, duration(person.time_seconds)),
        h('td', {}, person.time_per_image === null ? '–' : duration(person.time_per_image)),
        h('td', {}, person.predictions_accepted + person.predictions_rejected
            ? `${person.predictions_accepted.toLocaleString()} / ${(person.predictions_accepted + person.predictions_rejected).toLocaleString()}`
            : '–'),
        h('td', {}, percent(person.accept_rate)),
        h('td', {}, `${person.reviews_accepted.toLocaleString()} / ${person.reviews_rejected.toLocaleString()}`),
        h('td', {}, score(person.agreement)),
        h('td', {}, score(person.accuracy)),
    )));
}

function renderDays(days: DayAnalytics[]): void {
    const body = requireId('an-days-body');
    if (!days.length) {
        body.replaceChildren(h('tr', {}, h('td', { colspan: '7', class: 'an-empty' }, 'No days in this period.')));
        return;
    }
    body.replaceChildren(...days.map((day) => h('tr', { 'data-day': day.day },
        h('th', { scope: 'row' }, day.day),
        h('td', {}, day.images.toLocaleString()),
        h('td', {}, day.objects.toLocaleString()),
        h('td', {}, duration(day.time_seconds)),
        h('td', {}, day.reviewed.toLocaleString()),
        h('td', {}, day.predictions_accepted.toLocaleString()),
        h('td', {}, day.predictions_rejected.toLocaleString()),
    )));
}

function initTabs(): void {
    const tabs = [requireId<HTMLButtonElement>('an-tab-people'), requireId<HTMLButtonElement>('an-tab-days')];
    const panels = [requireId('an-panel-people'), requireId('an-panel-days')];
    const select = (index: number, focus = false): void => {
        tabs.forEach((tab, i) => {
            const active = i === index;
            tab.classList.toggle('is-active', active);
            tab.setAttribute('aria-selected', String(active));
            tab.tabIndex = active ? 0 : -1;
            panels[i].hidden = !active;
        });
        if (focus) tabs[index].focus();
    };
    tabs.forEach((tab, index) => {
        tab.addEventListener('click', () => select(index));
        tab.addEventListener('keydown', (event) => {
            if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
                event.preventDefault();
                select((index + (event.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length, true);
            } else if (event.key === 'Home') {
                event.preventDefault();
                select(0, true);
            } else if (event.key === 'End') {
                event.preventDefault();
                select(tabs.length - 1, true);
            }
        });
    });
}

const today = new Date();
let span: DateSpan = {
    from: new Date(today.getFullYear(), today.getMonth(), today.getDate() - 29),
    to: new Date(today.getFullYear(), today.getMonth(), today.getDate()),
};

const period = () => ({ from: dayIso(span.from), to: dayIso(span.to), tz: timeZone });
const loads = latest();

async function load(): Promise<void> {
    const feedback = requireId('an-feedback');
    feedback.textContent = 'Loading…';
    const isLatest = loads.begin();
    try {
        const data = await api.images.analytics(config.projectName, period());
        if (!isLatest()) return;
        renderSummary(data);
        renderPeople(data.people);
        renderDays(data.by_day);
        feedback.textContent = `${data.from_date} to ${data.to_date} · ${data.people.length === 1 ? '1 person' : `${data.people.length} people`} · days in ${data.tz}`;
    } catch (error) {
        if (!isLatest()) return;
        // Those of the period before would pass for those of this one.
        for (const id of ['an-summary', 'an-people-body', 'an-days-body']) requireId(id).replaceChildren();
        flashRetry(feedback, 'Could not load the analytics', error, () => void load());
    }
}

function init(): void {
    initTabs();
    requireId('an-range').replaceChildren(dateRange({
        label: 'Period',
        value: span,
        latest: today,
        onChange: (next) => {
            span = next;
            void load();
        },
    }));
    const exporting = requireId<HTMLButtonElement>('an-export');
    exporting.addEventListener('click', () => void whileBusy(exporting, async () => {
        try {
            const response = await api.images.analyticsCsv(config.projectName, period());
            saveFile(await receiveFile(response, `${config.projectName}_analytics.csv`));
        } catch (error) {
            notifyError('Could not export the analytics', error);
        }
    }));
    void load();
}

init();
