/**
 * The Webhooks panel, shared by a project's settings page and the admin
 * console: list subscriptions, create or edit one (URL, name, events, enabled),
 * show the signing secret once, send a test delivery, and read the delivery
 * log with status, response excerpt, latency and redeliver.
 *
 * Everything goes through /api/v1/webhooks; the page holds no rule the API
 * does not enforce (URL checks, event names, permissions).
 */

import { request } from './api.js';
import { errorText, h } from './dom.js';
import { vfConfirm } from './ui/dialog.js';
import { notify, notifyError } from './ui/tray.js';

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

interface WebhookCreated extends WebhookInfo {
    secret: string;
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

export interface WebhooksOptions {
    scope: 'project' | 'org';
    project?: string;
    org?: string;
    writer: boolean;
}

const GROUPS: Array<[string, string]> = [
    ['annotations', 'Annotations and predictions'],
    ['annotation', 'Annotations and predictions'],
    ['predictions', 'Annotations and predictions'],
    ['flag', 'Annotations and predictions'],
    ['images', 'Items and workflow'],
    ['image', 'Items and workflow'],
    ['comment', 'Comments and issues'],
    ['issue', 'Comments and issues'],
    ['class', 'Classes, tasks and schema'],
    ['task', 'Classes, tasks and schema'],
    ['schema', 'Classes, tasks and schema'],
    ['column', 'Classes, tasks and schema'],
    ['response', 'Classes, tasks and schema'],
    ['meta', 'Classes, tasks and schema'],
    ['track', 'Video and OCR'],
    ['ocr', 'Video and OCR'],
    ['project', 'Projects and versions'],
    ['guide', 'Projects and versions'],
    ['commit', 'Projects and versions'],
    ['branch', 'Projects and versions'],
    ['tag', 'Projects and versions'],
    ['annotation_set', 'Projects and versions'],
    ['org', 'Organisation'],
    ['member', 'Organisation'],
    ['invitation', 'Organisation'],
    ['user', 'Organisation'],
];

const GROUP_OF = new Map(GROUPS);
const GROUP_ORDER = [...new Set(GROUPS.map(([, title]) => title)), 'Other'];

function ago(iso: string | null): string {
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

function when(iso: string): string {
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? iso : date.toLocaleString();
}

const statusPill = (status: DeliveryInfo['status']): HTMLElement =>
    h('span', { class: `vh-status vh-status--${status}` }, status);

function clip(text: string, limit = 100): string {
    return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
}

/** Render the Webhooks panel into ``root``. */
export async function mountWebhooks(root: HTMLElement, options: WebhooksOptions): Promise<void> {
    let catalogue: string[] = [];
    let hooks: WebhookInfo[] = [];
    let selectedId: number | null = null;
    let editingId: number | null = null;
    let deliveries: DeliveryInfo[] = [];
    let pollTimer = 0;
    let loadSeq = 0;

    const query: Record<string, string> = options.scope === 'project'
        ? { project: options.project ?? '' }
        : { org: options.org ?? '' };

    // ---------------------------------------------------------------- header
    const newButton = h('button', {
        type: 'button', class: 'vf-btn vf-btn--primary', 'data-action': 'new-webhook',
        disabled: !options.writer,
    }, h('i', { class: 'fa-solid fa-plus', 'aria-hidden': 'true' }), 'New subscription');
    const intro = h('p', { class: 'vf-hint' },
        options.scope === 'project'
            ? 'Events of this project are POSTed as JSON to each enabled subscription, signed with '
              + 'HMAC-SHA256 in X-VisioFirm-Signature. Retries use exponential backoff.'
            : 'Organisation-wide subscriptions receive every documented event of the organisation’s '
              + 'projects. Project settings hold subscriptions scoped to one project.');
    const toolbar = h('div', { class: 'vh-head' }, intro, newButton);

    const secretBox = h('div', { class: 'vf-flash vf-flash-note vh-secret', hidden: true, role: 'status' });

    // ------------------------------------------------------------------ form
    const formFeedback = h('span', { class: 'vf-muted', 'aria-live': 'polite' });
    const nameInput = h('input', {
        class: 'vf-input', name: 'name', maxlength: '120', autocomplete: 'off',
        placeholder: 'e.g. Review notifications',
    });
    const urlInput = h('input', {
        class: 'vf-input', name: 'url', type: 'url', required: true, autocomplete: 'off',
        placeholder: 'https://receiver.example/hooks/visiofirm',
    });
    const enabledInput = h('input', { type: 'checkbox', name: 'enabled', 'aria-label': 'Subscription enabled' });
    enabledInput.checked = true;
    const eventsBox = h('div', { class: 'vh-events' });
    const everyBox = h('input', { type: 'checkbox', class: 'vf-check', name: 'events', value: '*', id: 'vh-every' });
    const everyLabel = h('label', { class: 'vh-check', for: 'vh-every' }, everyBox, ' Every event');
    const saveButton = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary' }, 'Save subscription');
    const cancelButton = h('button', { type: 'button', class: 'vf-btn', 'data-action': 'cancel-form' }, 'Cancel');
    // Under the settings section's own heading, or straight under the console page's.
    const level = options.scope === 'project' ? 'h3' : 'h2';
    const formTitle = h(level, { class: 'vh-form__title' }, 'New subscription');
    const form = h('form', { class: 'vf-form vf-form--plain vh-form', hidden: true, novalidate: true },
        formTitle,
        h('div', { class: 'vh-form__grid' },
            h('label', {}, 'Name', nameInput),
            h('label', {}, 'URL', urlInput)),
        h('fieldset', { class: 'vh-events-field' },
            h('legend', {}, 'Events'),
            everyLabel,
            eventsBox),
        h('div', { class: 'vh-form__row' },
            h('label', { class: 'vh-switch-row' },
                h('span', {}, 'Enabled'),
                h('span', { class: 'vf-switch' }, enabledInput, h('span', {}))),
            h('span', { class: 'vh-spacer' }),
            saveButton, cancelButton, formFeedback));

    function eventInputs(): HTMLInputElement[] {
        return Array.from(eventsBox.querySelectorAll<HTMLInputElement>('input[type="checkbox"]'));
    }

    function buildEventPicker(): void {
        eventsBox.replaceChildren();
        const byGroup = new Map<string, string[]>();
        for (const event of catalogue) {
            const prefix = event.split('.')[0];
            const title = GROUP_OF.get(prefix) ?? 'Other';
            const list = byGroup.get(title) ?? [];
            list.push(event);
            byGroup.set(title, list);
        }
        for (const title of GROUP_ORDER) {
            const events = byGroup.get(title);
            if (!events || !events.length) continue;
            const group = h('fieldset', { class: 'vh-event-group' }, h('legend', {}, title));
            const grid = h('div', { class: 'vh-event-grid' });
            for (const event of events) {
                const id = `vh-ev-${event.replace(/[^a-z0-9]+/gi, '-')}`;
                const box = h('input', { type: 'checkbox', class: 'vf-check', name: 'events', value: event, id });
                grid.append(h('label', { class: 'vh-check', for: id }, box, ` ${event}`));
            }
            group.append(grid);
            eventsBox.append(group);
        }
        everyBox.addEventListener('change', () => {
            if (everyBox.checked) {
                for (const box of eventInputs()) box.checked = false;
            }
        });
        eventsBox.addEventListener('change', (event) => {
            const target = event.target;
            if (target instanceof HTMLInputElement && target.checked) everyBox.checked = false;
        });
    }

    function showCustomPatterns(patterns: string[]): void {
        eventsBox.querySelector('.vh-custom-group')?.remove();
        if (!patterns.length) return;
        const group = h('fieldset', { class: 'vh-event-group vh-custom-group' }, h('legend', {}, 'Custom patterns'));
        const grid = h('div', { class: 'vh-event-grid' });
        for (const pattern of patterns) {
            const id = `vh-cp-${pattern.replace(/[^a-z0-9]+/gi, '-')}`;
            const box = h('input', {
                type: 'checkbox', class: 'vf-check', name: 'events', value: pattern, id,
            });
            box.checked = true;
            grid.append(h('label', { class: 'vh-check', for: id }, box, ` ${pattern}`));
        }
        group.append(grid);
        eventsBox.prepend(group);
    }

    function openForm(hook: WebhookInfo | null): void {
        editingId = hook?.id ?? null;
        formTitle.textContent = hook ? `Edit subscription · ${hook.name || hook.url}` : 'New subscription';
        nameInput.value = hook?.name ?? '';
        urlInput.value = hook?.url ?? '';
        enabledInput.checked = hook?.enabled ?? true;
        const selected = new Set(hook?.events ?? ['*']);
        showCustomPatterns(
            (hook?.events ?? []).filter((event) => event !== '*' && !catalogue.includes(event))
        );
        everyBox.checked = selected.has('*');
        for (const box of eventInputs()) box.checked = selected.has(box.value);
        formFeedback.textContent = '';
        secretBox.hidden = true;
        form.hidden = false;
        nameInput.focus();
    }

    function closeForm(): void {
        form.hidden = true;
        editingId = null;
        formFeedback.textContent = '';
    }

    async function saveForm(): Promise<void> {
        const events: string[] = [];
        if (everyBox.checked) events.push('*');
        else {
            for (const box of eventInputs()) if (box.checked) events.push(box.value);
        }
        const url = urlInput.value.trim();
        if (!events.length) {
            formFeedback.textContent = 'Choose at least one event, or “Every event”.';
            return;
        }
        const body: Record<string, unknown> = {
            name: nameInput.value.trim(),
            url,
            events,
            enabled: enabledInput.checked,
        };
        if (!editingId) body[options.scope] = options.scope === 'project' ? options.project : options.org;
        saveButton.disabled = true;
        try {
            if (editingId) {
                await request<WebhookInfo>('PATCH', `/webhooks/${editingId}`, { json: body });
                notify({ tone: 'ok', title: 'Subscription saved' });
            } else {
                const created = await request<WebhookCreated>('POST', '/webhooks', { json: body });
                selectedId = created.id;
                showSecret(created.secret);
                notify({ tone: 'ok', title: 'Subscription created', body: 'Copy its signing secret now; it is shown once.' });
            }
            closeForm();
            await loadHooks();
            await loadDeliveries();
        } catch (error) {
            notifyError('Could not save the subscription', error);
            formFeedback.textContent = errorText(error);
        } finally {
            saveButton.disabled = false;
        }
    }

    function showSecret(secret: string): void {
        const code = h('code', { class: 'vh-secret__value' }, secret);
        const copy = h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm', 'data-action': 'copy-secret',
            onclick: () => void navigator.clipboard.writeText(secret).then(() => {
                notify({ tone: 'ok', title: 'Signing secret copied' });
            }).catch(() => {
                notify({ tone: 'error', title: 'Could not copy', body: 'Select the secret and copy it by hand.' });
            }),
        }, h('i', { class: 'fa-solid fa-copy', 'aria-hidden': 'true' }), 'Copy');
        const dismiss = h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm', 'aria-label': 'Hide the signing secret',
            onclick: () => { secretBox.hidden = true; },
        }, 'Hide');
        secretBox.replaceChildren(
            h('div', { class: 'vh-secret__text' },
                h('strong', {}, 'Signing secret — shown once.'),
                h('span', {}, ' Verify X-VisioFirm-Signature as sha256=HMAC-SHA256(secret, raw body).')),
            h('div', { class: 'vh-secret__row' }, code, copy, dismiss));
        secretBox.hidden = false;
    }

    // ------------------------------------------------------------------ list
    const listHolder = h('div', { class: 'vh-list' });
    const logTitle = h(level, { class: 'vh-log__title' }, 'Delivery log');
    const logHolder = h('div', { class: 'vh-log-table' });
    const refreshButton = h('button', {
        type: 'button', class: 'vf-btn vf-btn--sm', 'data-action': 'refresh-deliveries',
        onclick: () => void loadDeliveries(),
    }, h('i', { class: 'fa-solid fa-rotate-right', 'aria-hidden': 'true' }), 'Refresh');
    const logSection = h('section', { class: 'vh-log', 'aria-label': 'Delivery log' },
        h('div', { class: 'vh-log__head' }, logTitle, h('span', { class: 'vh-spacer' }), refreshButton),
        logHolder);

    function renderList(): void {
        if (!hooks.length) {
            listHolder.replaceChildren(h('p', { class: 'vh-empty' }, 'No webhook subscriptions yet.'));
            return;
        }
        const rows = hooks.map((hook) => {
            const label = hook.name || hook.url;
            const eventsText = hook.events.join(', ');
            const switchInput = h('input', { type: 'checkbox', 'aria-label': `Enable ${label}` });
            switchInput.checked = hook.enabled;
            switchInput.disabled = !options.writer;
            switchInput.addEventListener('change', () => {
                void request<WebhookInfo>('PATCH', `/webhooks/${hook.id}`, { json: { enabled: switchInput.checked } })
                    .then(() => loadHooks())
                    .catch((error) => {
                        switchInput.checked = !switchInput.checked;
                        notifyError('Could not change the subscription', error);
                    });
            });
            const testButton = h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm', 'data-action': 'test-webhook',
                disabled: !options.writer, 'aria-label': `Send test to ${label}`,
            }, 'Send test');
            testButton.addEventListener('click', () => { void sendTest(hook, testButton); });
            const logButton = h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm', 'data-action': 'show-deliveries',
                'aria-pressed': String(selectedId === hook.id), 'aria-label': `Delivery log for ${label}`,
            }, 'Log');
            logButton.addEventListener('click', () => {
                window.clearTimeout(pollTimer);
                pollTimer = 0;
                selectedId = hook.id;
                renderList();
                void loadDeliveries();
            });
            const editButton = h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm', 'data-action': 'edit-webhook',
                disabled: !options.writer, 'aria-label': `Edit ${label}`,
            }, 'Edit');
            editButton.addEventListener('click', () => openForm(hook));
            const deleteButton = h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm vf-btn--danger', 'data-action': 'delete-webhook',
                disabled: !options.writer, 'aria-label': `Delete ${label}`,
            }, 'Delete');
            deleteButton.addEventListener('click', () => { void removeHook(hook); });
            return h('tr', { 'data-id': String(hook.id), class: selectedId === hook.id ? 'is-selected' : '' },
                h('td', {}, h('strong', {}, hook.name || '—'), hook.scope === 'org' ? h('span', { class: 'vh-scope' }, 'org') : null),
                h('td', { class: 'vh-url' }, h('code', {}, clip(hook.url, 60))),
                h('td', { class: 'vh-events-cell' }, clip(eventsText, 60)),
                h('td', {}, h('label', { class: 'vf-switch vf-switch--sm' }, switchInput, h('span', {}))),
                h('td', {}, hook.last_status
                    ? h('span', {}, hook.last_status, h('small', { class: 'vh-ago' }, ` ${ago(hook.last_delivery_at)}`))
                    : h('span', { class: 'vf-muted' }, 'Never')),
                h('td', { class: 'vh-actions' }, testButton, logButton, editButton, deleteButton));
        });
        listHolder.replaceChildren(h('div', { class: 'vf-table-wrap' },
            h('table', { class: 'vf-table vh-table' },
                h('thead', {}, h('tr', {},
                    h('th', { scope: 'col' }, 'Subscription'), h('th', { scope: 'col' }, 'URL'),
                    h('th', { scope: 'col' }, 'Events'), h('th', { scope: 'col' }, 'On'),
                    h('th', { scope: 'col' }, 'Last delivery'), h('th', { scope: 'col' }, 'Actions'))),
                h('tbody', {}, ...rows))));
    }

    function renderDeliveries(): void {
        const hook = hooks.find((item) => item.id === selectedId) ?? null;
        logTitle.textContent = hook ? `Delivery log · ${hook.name || hook.url}` : 'Delivery log';
        if (!hook) {
            logHolder.replaceChildren(h('p', { class: 'vh-empty' }, 'Choose a subscription’s Log to see its deliveries.'));
            return;
        }
        if (!deliveries.length) {
            logHolder.replaceChildren(h('p', { class: 'vh-empty' }, 'No deliveries yet. Save annotations or send a test.'));
            return;
        }
        const rows = deliveries.map((delivery) => {
            const responseText = delivery.error
                ?? (delivery.response_status !== null
                    ? `${delivery.response_status}${delivery.response_excerpt ? ` · ${clip(delivery.response_excerpt, 80)}` : ''}`
                    : '');
            const retry = h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm', 'data-action': 'redeliver',
                'data-delivery': String(delivery.id), disabled: !options.writer,
                'aria-label': `Redeliver event ${delivery.event} from ${when(delivery.created_at)}`,
            }, 'Redeliver');
            retry.addEventListener('click', () => { void redeliver(delivery, retry); });
            return h('tr', { 'data-delivery': String(delivery.id), 'data-event': delivery.event },
                h('td', {}, h('span', { 'data-tip': when(delivery.created_at) }, ago(delivery.created_at))),
                h('td', {}, h('code', {}, delivery.event)),
                h('td', {}, statusPill(delivery.status)),
                h('td', {}, String(delivery.attempts)),
                h('td', { class: 'vh-response' }, responseText),
                h('td', {}, delivery.duration_ms !== null ? `${delivery.duration_ms} ms` : '—'),
                h('td', { class: 'vh-actions' }, retry));
        });
        logHolder.replaceChildren(h('div', { class: 'vf-table-wrap' },
            h('table', { class: 'vf-table vh-table vh-deliveries' },
                h('thead', {}, h('tr', {},
                    h('th', { scope: 'col' }, 'When'), h('th', { scope: 'col' }, 'Event'),
                    h('th', { scope: 'col' }, 'Status'), h('th', { scope: 'col' }, 'Tries'),
                    h('th', { scope: 'col' }, 'Response'), h('th', { scope: 'col' }, 'Latency'),
                    h('th', { scope: 'col' }, 'Actions'))),
                h('tbody', {}, ...rows))));
    }

    async function loadHooks(): Promise<void> {
        const items = await request<WebhookInfo[]>('GET', '/webhooks', { query });
        hooks = options.scope === 'org' ? items.filter((item) => item.scope === 'org') : items;
        if (selectedId !== null && !hooks.some((item) => item.id === selectedId)) selectedId = null;
        if (selectedId === null && hooks.length) selectedId = hooks[0].id;
        renderList();
    }

    function schedulePoll(): void {
        window.clearTimeout(pollTimer);
        if (!deliveries.some((item) => item.status === 'pending')) return;
        pollTimer = window.setTimeout(() => { void loadDeliveries(); }, 700);
    }

    async function loadDeliveries(): Promise<void> {
        const seq = ++loadSeq;
        const wanted = selectedId;
        window.clearTimeout(pollTimer);
        pollTimer = 0;
        if (wanted === null) {
            deliveries = [];
            renderDeliveries();
            return;
        }
        let found: DeliveryInfo[];
        try {
            found = await request<DeliveryInfo[]>('GET', `/webhooks/${wanted}/deliveries`, {
                query: { limit: 50 },
            });
        } catch (error) {
            if (seq === loadSeq) {
                logHolder.replaceChildren(h('p', { class: 'vf-flash vf-flash-error' }, errorText(error)));
            }
            return;
        }
        if (seq !== loadSeq || wanted !== selectedId) return;
        deliveries = found;
        renderDeliveries();
        schedulePoll();
    }

    async function sendTest(hook: WebhookInfo, button: HTMLButtonElement): Promise<void> {
        button.disabled = true;
        try {
            const delivery = await request<DeliveryInfo>('POST', `/webhooks/${hook.id}/test`);
            selectedId = hook.id;
            if (delivery.status === 'success') {
                notify({
                    tone: 'ok', title: 'Test delivered',
                    body: `${delivery.response_status ?? ''} in ${delivery.duration_ms ?? 0} ms`,
                });
            } else {
                notify({
                    tone: 'error', title: 'Test delivery failed',
                    body: delivery.error ?? `HTTP ${delivery.response_status ?? 'error'}`,
                });
            }
            await loadHooks();
            await loadDeliveries();
        } catch (error) {
            notifyError('Could not send a test delivery', error);
        } finally {
            button.disabled = !options.writer;
        }
    }

    async function redeliver(delivery: DeliveryInfo, button: HTMLButtonElement): Promise<void> {
        if (selectedId === null) return;
        button.disabled = true;
        try {
            const created = await request<DeliveryInfo>('POST', `/webhooks/${selectedId}/deliveries/${delivery.id}/redeliver`);
            notify({ tone: 'info', title: 'Redelivery queued', body: `Delivery #${created.id}` });
            await loadDeliveries();
            await loadHooks();
        } catch (error) {
            notifyError('Could not redeliver', error);
            button.disabled = !options.writer;
        }
    }

    async function removeHook(hook: WebhookInfo): Promise<void> {
        const label = hook.name || hook.url;
        const ok = await vfConfirm({
            title: `Delete “${label}”?`,
            body: 'Its delivery log is removed too, and events stop being sent to it.',
            confirm: 'Delete subscription',
            danger: true,
        });
        if (!ok) return;
        try {
            await request('DELETE', `/webhooks/${hook.id}`);
            if (selectedId === hook.id) selectedId = null;
            notify({ tone: 'ok', title: 'Subscription deleted' });
            await loadHooks();
            await loadDeliveries();
        } catch (error) {
            notifyError('Could not delete the subscription', error);
        }
    }

    newButton.addEventListener('click', () => openForm(null));
    cancelButton.addEventListener('click', closeForm);
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        void saveForm();
    });

    root.replaceChildren(toolbar, secretBox, form, listHolder, logSection);
    try {
        const response = await request<{ events: string[] }>('GET', '/webhooks/events');
        catalogue = response.events;
        buildEventPicker();
        await loadHooks();
        await loadDeliveries();
    } catch (error) {
        listHolder.replaceChildren(h('p', { class: 'vf-flash vf-flash-error' }, `Could not load webhooks: ${errorText(error)}`));
    }
}
