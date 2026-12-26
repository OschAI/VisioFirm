/** One incident, beside the list: what happened, and Resolve, Ignore or Copy as GitHub issue. */
import { h, plural } from '../core/dom.js';
import { copyText } from '../core/clipboard.js';
import { latest } from '../core/latest.js';
import { whileBusy } from '../ui/busy.js';
import { notifyError } from '../ui/tray.js';
import { ago } from './format.js';
import { copyButton, eventPanel, tracebackBlock } from './incidentEvent.js';
import { panel, pill } from './parts.js';
import { get, send, show } from './requests.js';
import type { GithubIssue, IncidentDetail, IncidentStatus } from './types.js';

/** The incidents picked from the list: one that loads after a later one is not shown. */
const picks = latest();

const actionButton = (action: string, icon: string, text: string, act: () => Promise<void>, look = '', disabled = false): HTMLButtonElement => {
    const button: HTMLButtonElement = h('button', {
        type: 'button', class: `vf-btn${look}`, 'data-action': action, disabled, onclick: () => void whileBusy(button, act),
    }, icon && h('i', { class: icon, 'aria-hidden': 'true' }), text);
    return button;
};

function actions({ id, status }: IncidentDetail, feedback: HTMLElement): HTMLElement {
    const set = async (to: IncidentStatus): Promise<void> => {
        try {
            await send('PATCH', `/incidents/${id}`, { status: to });
            await show('incidents');
        } catch (error) {
            notifyError('Could not change the incident', error, { retry: () => void set(to) });
        }
    };
    const copy = async (): Promise<void> => {
        try {
            const issue = await get<GithubIssue>(`/incidents/${id}/github-issue`);
            await copyText(`${issue.title}\n\n${issue.body}`);
            feedback.replaceChildren(h('p', { class: 'vf-flash vf-flash-ok' }, 'Copied, redacted. ',
                h('a', { href: issue.url, target: '_blank', rel: 'noreferrer' }, 'Open a new issue on GitHub ↗')));
        } catch (error) {
            notifyError('Could not copy the issue', error);
        }
    };
    return h('div', { class: 'inc-acts' },
        status === 'open'
            ? actionButton('resolved', 'fa-solid fa-check', 'Resolve', () => set('resolved'), ' vf-btn--primary')
            : actionButton('open', 'fa-solid fa-rotate-left', 'Reopen', () => set('open'), ' vf-btn--primary'),
        actionButton('ignored', '', 'Ignore', () => set('ignored'), '', status === 'ignored'),
        actionButton('github', 'fa-regular fa-copy', 'Copy as GitHub issue', copy));
}

/** Read an incident and show it in `aside`, unless another one was picked since. */
export async function showIncident(aside: HTMLElement, id: string): Promise<void> {
    const isLatest = picks.begin();
    const found = await get<IncidentDetail>(`/incidents/${id}`);
    if (!isLatest()) return;
    const { latest: event } = found;
    const feedback = h('div', { 'aria-live': 'polite' });
    aside.replaceChildren(
        h('section', { class: 'adm-panel' },
            h('div', { class: 'inc-tags' }, pill(found.source, found.source),
                pill(found.status, found.status === 'open' ? 'bad' : found.status === 'resolved' ? 'ok' : ''), pill(found.release),
                h('span', { class: 'adm-spacer' }), copyButton(`inc ${found.id.slice(0, 4)}`, 'incident id', found.id)),
            h('h2', { class: 'inc-title-big' }, `${found.title}: ${found.message}`),
            h('p', { class: 'adm-note inc-where' }, found.culprit, ' · ', h('b', {}, plural(found.count, 'event')),
                ` · ${found.people} ${found.people === 1 ? 'person' : 'people'} · first ${ago(found.first_seen)}, last ${ago(found.last_seen)}`)),
        event?.traceback
            ? panel(`Traceback · latest event${event.request_id ? ` · req ${event.request_id.slice(0, 8)}` : ''}`, null, tracebackBlock(event.traceback))
            : '',
        event ? eventPanel(event) : '',
        actions(found, feedback),
        feedback,
        h('p', { class: 'inc-muted' }, '"Copy as GitHub issue" strips tokens, e-mails, file paths under the cache folder and image names. Resolved incidents reopen when they happen again on a newer release.'),
    );
}
