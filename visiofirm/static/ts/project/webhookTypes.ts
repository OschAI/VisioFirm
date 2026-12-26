/** Webhook subscriptions and their deliveries, as the API gives them. */
import { h } from '../core/dom.js';

export interface WebhookInfo {
    id: number;
    name: string;
    url: string;
    events: string[];
    enabled: boolean;
    scope: 'project' | 'org';
    project: string | null;
    org: string;
    created_at: string;
    last_status: string | null;
    last_delivery_at: string | null;
}

export interface DeliveryInfo {
    id: number;
    webhook_id: number;
    event: string;
    event_id: string;
    status: 'pending' | 'success' | 'failed';
    attempts: number;
    response_status: number | null;
    response_excerpt: string | null;
    error: string | null;
    duration_ms: number | null;
    created_at: string;
    completed_at: string | null;
    next_attempt_at: string | null;
}

export type WebhooksOptions = {
    writer: boolean;
    /** Told how to ask whether something in the panel is not saved. */
    watchUnsaved?: (isUnsaved: () => boolean) => void;
} & ({ scope: 'project'; project: string } | { scope: 'org'; org: string });

export const titleOf = (hook: WebhookInfo): string => hook.name || hook.url;

export const clip = (text: string, limit: number): string => (text.length > limit ? `${text.slice(0, limit - 1)}…` : text);

export function ago(iso: string | null): string {
    if (!iso) return 'never';
    const seconds = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
    if (seconds < 60) return 'just now';
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return `${minutes} min ago`;
    const hours = Math.round(minutes / 60);
    if (hours < 24) return `${hours} h ago`;
    const days = Math.round(hours / 24);
    return days === 1 ? 'yesterday' : `${days} days ago`;
}

export const table = (look: string, titles: string[], rows: HTMLElement[]): HTMLElement =>
    h('div', { class: 'vf-table-wrap' }, h('table', { class: `vf-table vh-table${look}` },
        h('thead', {}, h('tr', {}, ...titles.map((title) => h('th', { scope: 'col' }, title)))),
        h('tbody', {}, ...rows)));
