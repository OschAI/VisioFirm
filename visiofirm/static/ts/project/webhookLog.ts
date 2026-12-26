/** What was sent to a webhook subscription: each delivery, its answer, and Redeliver. */
import { request } from '../core/api.js';
import { flashRetry, h } from '../core/dom.js';
import { latest } from '../core/latest.js';
import { whileBusy } from '../ui/busy.js';
import { loadingLine } from '../ui/listState.js';
import { notify, notifyError } from '../ui/tray.js';
import { ago, clip, table, titleOf, type DeliveryInfo, type WebhookInfo, type WebhooksOptions } from './webhookTypes.js';

const POLL_MS = 700;
const LIMIT = 50;

function when(iso: string): string {
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? iso : date.toLocaleString();
}

function answerOf({ error, response_status: status, response_excerpt: excerpt }: DeliveryInfo): string {
    return error ?? (status === null ? '' : `${status}${excerpt ? ` · ${clip(excerpt, 80)}` : ''}`);
}

export interface WebhookLog {
    element: HTMLElement;
    /** Show the deliveries of a subscription, or none. */
    show(hook: WebhookInfo | null): Promise<void>;
}

/** `redelivered` is called once an event was sent again. */
export function webhookLog({ scope, writer }: WebhooksOptions, redelivered: () => void): WebhookLog {
    let hook: WebhookInfo | null = null;
    let timer = 0;
    /** The subscription whose deliveries are in the table. */
    let listed: number | null = null;
    const loads = latest();
    const title = h(scope === 'project' ? 'h3' : 'h2', { class: 'vh-log__title' }, 'Delivery log');
    const holder = h('div', { class: 'vh-log-table' });
    const say = (text: string): void => holder.replaceChildren(h('p', { class: 'vh-empty' }, text));
    const element = h('section', { class: 'vh-log', 'aria-label': 'Delivery log' },
        h('div', { class: 'vh-log__head' }, title, h('span', { class: 'vh-spacer' }),
            h('button', { type: 'button', class: 'vf-btn vf-btn--sm', 'data-action': 'refresh-deliveries', onclick: () => void load() },
                h('i', { class: 'fa-solid fa-rotate-right', 'aria-hidden': 'true' }), 'Refresh')),
        holder);

    async function redeliver({ id }: DeliveryInfo): Promise<void> {
        if (!hook) return;
        try {
            const created = await request<DeliveryInfo>('POST', `/webhooks/${hook.id}/deliveries/${id}/redeliver`);
            notify({ tone: 'info', title: 'Redelivery queued', body: `Delivery #${created.id}` });
            redelivered();
        } catch (error) {
            notifyError('Could not redeliver', error);
        }
    }

    function row(delivery: DeliveryInfo): HTMLElement {
        const again: HTMLButtonElement = h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm', 'data-action': 'redeliver', 'data-delivery': String(delivery.id), disabled: !writer,
            'aria-label': `Redeliver event ${delivery.event} from ${when(delivery.created_at)}`,
            onclick: () => void whileBusy(again, () => redeliver(delivery)),
        }, 'Redeliver');
        return h('tr', { 'data-delivery': String(delivery.id), 'data-event': delivery.event },
            h('td', {}, h('span', { 'data-tip': when(delivery.created_at) }, ago(delivery.created_at))),
            h('td', {}, h('code', {}, delivery.event)),
            h('td', {}, h('span', { class: `vh-status vh-status--${delivery.status}` }, delivery.status)),
            h('td', {}, String(delivery.attempts)),
            h('td', { class: 'vh-response' }, answerOf(delivery)),
            h('td', {}, delivery.duration_ms !== null ? `${delivery.duration_ms} ms` : '—'),
            h('td', { class: 'vh-actions' }, again));
    }

    async function load(): Promise<void> {
        const isLatest = loads.begin();
        window.clearTimeout(timer);
        title.textContent = hook ? `Delivery log · ${titleOf(hook)}` : 'Delivery log';
        if (!hook) {
            say('Choose a subscription’s Log to see its deliveries.');
            return;
        }
        // Read again, the rows there are stay until then; those of another subscription do not.
        if (listed !== hook.id) holder.replaceChildren(loadingLine('the deliveries'));
        try {
            const deliveries = await request<DeliveryInfo[]>('GET', `/webhooks/${hook.id}/deliveries`, { query: { limit: LIMIT } });
            if (!isLatest()) return;
            listed = hook.id;
            if (deliveries.length) {
                holder.replaceChildren(table(' vh-deliveries', ['When', 'Event', 'Status', 'Tries', 'Response', 'Latency', 'Actions'], deliveries.map(row)));
            } else say('No deliveries yet. Save annotations or send a test.');
            // Until each has its answer, while the log is on the page.
            if (element.isConnected && deliveries.some(({ status }) => status === 'pending')) {
                timer = window.setTimeout(() => { void load(); }, POLL_MS);
            }
        } catch (error) {
            if (isLatest()) flashRetry(holder, 'Could not load the deliveries', error, () => void load());
        }
    }

    return {
        element,
        show(next) {
            hook = next;
            return load();
        },
    };
}
