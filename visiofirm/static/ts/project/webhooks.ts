/**
 * The Webhooks panel, shared by a project's settings page and the admin
 * console: list subscriptions, create or edit one (URL, name, events, enabled),
 * show the signing secret once, send a test delivery, and read the delivery
 * log with status, response excerpt, latency and redeliver.
 *
 * Everything goes through /api/v1/webhooks; the page holds no rule the API
 * does not enforce (URL checks, event names, permissions).
 */
import { request } from '../core/api.js';
import { flashRetry, h } from '../core/dom.js';
import { latest } from '../core/latest.js';
import { whileBusy } from '../ui/busy.js';
import { copyFor } from '../ui/copy.js';
import { vfConfirm } from '../ui/dialog.js';
import { loadingLine } from '../ui/listState.js';
import { notify, notifyError } from '../ui/tray.js';
import { webhookForm } from './webhookForm.js';
import { webhookLog } from './webhookLog.js';
import { ago, clip, table, titleOf, type DeliveryInfo, type WebhookInfo, type WebhooksOptions } from './webhookTypes.js';

const INTRO = {
    project: 'Events of this project are POSTed as JSON to each enabled subscription, signed with '
        + 'HMAC-SHA256 in X-VisioFirm-Signature. Retries use exponential backoff.',
    org: 'Workspace-wide subscriptions receive every documented event of the workspace’s '
        + 'projects. Project settings hold subscriptions scoped to one project.',
};

/** A new subscription's signing secret, shown once. */
function showSecret(box: HTMLElement, secret: string): void {
    const button = (props: Record<string, string>, onclick: () => void, ...content: Array<Node | string>) =>
        h('button', { type: 'button', class: 'vf-btn vf-btn--sm', onclick, ...props }, ...content);
    box.replaceChildren(
        h('div', { class: 'vh-secret__text' },
            h('strong', {}, 'Signing secret — shown once.'),
            h('span', {}, ' Verify X-VisioFirm-Signature as sha256=HMAC-SHA256(secret, raw body).')),
        h('div', { class: 'vh-secret__row' },
            h('code', { class: 'vh-secret__value' }, secret),
            button({ 'data-action': 'copy-secret' }, () => void copyFor(secret, () => { notify({ tone: 'ok', title: 'Signing secret copied' }); }),
                h('i', { class: 'fa-solid fa-copy', 'aria-hidden': 'true' }), 'Copy'),
            button({ 'aria-label': 'Hide the signing secret' }, () => { box.hidden = true; }, 'Hide')));
    box.hidden = false;
}

/** What a row's controls do. */
interface RowActions {
    enable(hook: WebhookInfo, on: boolean): Promise<void>;
    test(hook: WebhookInfo): Promise<void>;
    showLog(hook: WebhookInfo): void;
    edit(hook: WebhookInfo): void;
    remove(hook: WebhookInfo): Promise<void>;
}

/** `actions` is null for a subscription that is only named here: a project's page lists its organisation's too. */
function hookRow(hook: WebhookInfo, selected: boolean, writer: boolean, actions: RowActions | null): HTMLElement {
    const name = titleOf(hook);
    const enabled = h('input', { type: 'checkbox', 'aria-label': `Enable ${name}`, checked: hook.enabled, disabled: !writer || !actions });
    enabled.addEventListener('change', () => void actions?.enable(hook, enabled.checked));
    const button = (action: string, label: string, text: string, act: () => Promise<void> | void, reads = false) => {
        const element = h('button', {
            type: 'button', class: `vf-btn vf-btn--sm${action === 'delete-webhook' ? ' vf-btn--danger' : ''}`, 'data-action': action,
            'aria-label': `${label} ${name}`, disabled: !writer && !reads,
        }, text);
        element.addEventListener('click', () => void whileBusy(element, async () => { await act(); }));
        return element;
    };
    const controls = (does: RowActions): HTMLElement[] => {
        const log = button('show-deliveries', 'Delivery log for', 'Log', () => does.showLog(hook), true);
        log.setAttribute('aria-pressed', String(selected));
        return [
            button('test-webhook', 'Send test to', 'Send test', () => does.test(hook)), log,
            button('edit-webhook', 'Edit', 'Edit', () => does.edit(hook)),
            button('delete-webhook', 'Delete', 'Delete', () => does.remove(hook)),
        ];
    };
    return h('tr', { 'data-id': String(hook.id), class: selected ? 'is-selected' : '' },
        h('td', {}, h('strong', {}, hook.name || '—'), hook.scope === 'org' ? h('span', { class: 'vh-scope' }, 'org') : null),
        h('td', { class: 'vh-url' }, h('code', {}, clip(hook.url, 60))),
        h('td', { class: 'vh-events-cell' }, clip(hook.events.join(', '), 60)),
        h('td', {}, h('label', { class: 'vf-switch vf-switch--sm' }, enabled, h('span', {}))),
        h('td', {}, hook.last_status
            ? h('span', {}, hook.last_status, h('small', { class: 'vh-ago' }, ` ${ago(hook.last_delivery_at)}`))
            : h('span', { class: 'vf-muted' }, 'Never')),
        h('td', { class: 'vh-actions' },
            ...actions ? controls(actions) : [h('span', { class: 'vf-muted' }, 'Managed for the whole workspace')]));
}

function tellTest({ status, response_status: answer, duration_ms: ms, error }: DeliveryInfo): void {
    if (status === 'success') notify({ tone: 'ok', title: 'Test delivered', body: `${answer ?? ''} in ${ms ?? 0} ms` });
    else notify({ tone: 'error', title: 'Test delivery failed', body: error ?? `HTTP ${answer ?? 'error'}` });
}

async function askRemove(hook: WebhookInfo): Promise<boolean> {
    return vfConfirm({
        title: `Delete “${titleOf(hook)}”?`,
        body: 'Its delivery log is removed too, and events stop being sent to it.',
        confirm: 'Delete subscription',
        danger: true,
    });
}

/** Render the Webhooks panel into ``root``. */
export async function mountWebhooks(root: HTMLElement, options: WebhooksOptions): Promise<void> {
    const { writer } = options;
    const query = options.scope === 'project' ? { project: options.project } : { org: options.org };
    let hooks: WebhookInfo[] = [];
    /** The subscription whose deliveries are shown. */
    let selected: number | null = null;
    const loads = latest();

    const secret = h('div', { class: 'vf-flash vf-flash-note vh-secret', hidden: true, role: 'status' });
    const list = h('div', { class: 'vh-list' });
    const log = webhookLog(options, () => void refresh());
    const form = webhookForm(options, (hook, shownOnce) => {
        if (shownOnce !== null) {
            selected = hook.id;
            showSecret(secret, shownOnce);
        }
        void refresh();
    });
    options.watchUnsaved?.(form.isEdited);
    const edit = async (hook: WebhookInfo | null): Promise<void> => {
        if (form.isEdited() && !await vfConfirm({
            title: 'Discard what you typed in the open subscription?', body: 'It is not saved.', confirm: 'Discard', cancel: 'Keep editing',
        })) return;
        secret.hidden = true;
        form.open(hook);
    };
    const add = h('button', {
        type: 'button', class: 'vf-btn vf-btn--primary', 'data-action': 'new-webhook', disabled: true, onclick: () => void edit(null),
    }, h('i', { class: 'fa-solid fa-plus', 'aria-hidden': 'true' }), 'New subscription');

    const pickLog = (id: number | null): void => {
        selected = id;
        renderList();
        void log.show(hooks.find((hook) => hook.id === selected) ?? null);
    };
    const actions: RowActions = {
        enable: (hook, on) => change('Could not change the subscription', () =>
            request('PATCH', `/webhooks/${hook.id}`, { json: { enabled: on } })),
        test: (hook) => {
            // Its log is the one to look at now; another chosen before the answer stays.
            selected = hook.id;
            return change('Could not send a test delivery', async () =>
                tellTest(await request<DeliveryInfo>('POST', `/webhooks/${hook.id}/test`)));
        },
        showLog: (hook) => pickLog(hook.id),
        edit,
        remove: async (hook) => {
            if (!(await askRemove(hook))) return;
            await change('Could not delete the subscription', async () => {
                await request('DELETE', `/webhooks/${hook.id}`);
                notify({ tone: 'ok', title: 'Subscription deleted' });
            });
        },
    };

    function renderList(): void {
        if (!hooks.length) list.replaceChildren(h('p', { class: 'vh-empty' }, 'No webhook subscriptions yet.'));
        else {
            list.replaceChildren(table('', ['Subscription', 'URL', 'Events', 'On', 'Last delivery', 'Actions'],
                hooks.map((hook) => hookRow(hook, hook.id === selected, writer, hook.scope === options.scope ? actions : null))));
        }
    }

    /** Make a change, and show the list as it is after it, whether it went well or not. */
    async function change(failure: string, act: () => Promise<unknown>): Promise<void> {
        try {
            await act();
        } catch (error) {
            notifyError(failure, error);
        }
        await refresh();
    }

    /** Read the subscriptions again, and the deliveries of the one selected. */
    async function refresh(): Promise<void> {
        const isLatest = loads.begin();
        try {
            const found = await request<WebhookInfo[]>('GET', '/webhooks', { query });
            if (!isLatest()) return;
            hooks = options.scope === 'org' ? found.filter(({ scope }) => scope === 'org') : found;
            pickLog(hooks.some(({ id }) => id === selected) ? selected : hooks.find(({ scope }) => scope === options.scope)?.id ?? null);
        } catch (error) {
            if (isLatest()) flashRetry(list, 'Could not load webhooks', error, () => void refresh());
        }
    }

    async function start(): Promise<void> {
        list.replaceChildren(loadingLine('the webhooks'));
        try {
            form.setCatalogue((await request<{ events: string[] }>('GET', '/webhooks/events')).events);
        } catch (error) {
            flashRetry(list, 'Could not load webhooks', error, () => void start());
            return;
        }
        add.disabled = !writer;
        await refresh();
    }

    root.replaceChildren(h('div', { class: 'vh-head' }, h('p', { class: 'vf-hint' }, INTRO[options.scope]), add),
        secret, form.element, list, log.element);
    await start();
}
