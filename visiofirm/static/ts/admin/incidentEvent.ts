/** What is known of an incident's latest event: the request, the traceback and what led to it. */
import { h } from '../core/dom.js';
import { copyFor } from '../ui/copy.js';
import { kv, panel } from './parts.js';
import type { IncidentEvent } from './types.js';

/** A reference, copied by a click on it. */
export function copyButton(text: string, label: string, value: string): HTMLButtonElement {
    const button = h('button', { type: 'button', class: 'inc-ref', 'aria-label': `Copy ${label}: ${text}` },
        text, h('i', { class: 'fa-regular fa-copy', 'aria-hidden': 'true' }));
    button.addEventListener('click', () => void copyFor(value, () => {
        button.classList.add('is-copied');
        window.setTimeout(() => button.classList.remove('is-copied'), 1500);
    }));
    return button;
}

/** The traceback with VisioFirm's own frames brought forward and the rest dimmed. */
export function tracebackBlock(text: string): HTMLElement {
    const pre = h('pre', { class: 'inc-tb', tabindex: '0', 'aria-label': 'Traceback' });
    const lines = text.trimEnd().split('\n');
    lines.forEach((line, index) => {
        const file = /^\s*File "([^"]+)"/.exec(line);
        const css = index === lines.length - 1 ? 'hl' : file ? (file[1].includes('visiofirm/') ? 'own' : 'dim') : /^Traceback|^\s*\^+\s*$/.test(line) ? 'dim' : '';
        pre.append(css ? h('span', { class: css }, line) : line, '\n');
    });
    return pre;
}

export function eventPanel(event: IncidentEvent): HTMLElement {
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
    const ran = job ?? tool;
    if (ran) rows.push(['Ran', ran]);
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
