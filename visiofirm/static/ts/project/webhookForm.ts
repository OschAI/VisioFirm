/** The form for a webhook subscription: its URL, name, events, and whether it is on. */
import { request } from '../core/api.js';
import { errorText, h, queryAll } from '../core/dom.js';
import { latest } from '../core/latest.js';
import { whileBusy } from '../ui/busy.js';
import { notify, notifyError } from '../ui/tray.js';
import { titleOf, type WebhookInfo, type WebhooksOptions } from './webhookTypes.js';

/** The headings the events are listed under, and the first word of those under each. */
const GROUPS: ReadonlyArray<readonly [title: string, prefixes: readonly string[]]> = [
    ['Annotations and suggestions', ['annotations', 'annotation', 'predictions', 'flag']],
    ['Items and workflow', ['images', 'image']],
    ['Comments and issues', ['comment', 'issue']],
    ['Classes, tasks and schema', ['class', 'task', 'schema', 'column', 'response', 'meta']],
    ['Video and model runs', ['track', 'tracking', 'preannotation', 'ocr', 'depth']],
    ['Projects and versions', ['project', 'guide', 'commit', 'branch', 'tag', 'annotation_set']],
    ['Workspace', ['org', 'member', 'invitation', 'user']],
];
const OTHER = 'Other';
const groupOf = (event: string): string => GROUPS.find(([, prefixes]) => prefixes.includes(event.split('.')[0]))?.[0] ?? OTHER;

function eventGroup(title: string, events: readonly string[], prefix: string, look = ''): HTMLElement | null {
    if (!events.length) return null;
    return h('fieldset', { class: `vh-event-group${look}` }, h('legend', {}, title),
        h('div', { class: 'vh-event-grid' }, ...events.map((event) => {
            const id = `${prefix}-${event.replace(/[^a-z0-9]+/gi, '-')}`;
            return h('label', { class: 'vh-check', for: id },
                h('input', { type: 'checkbox', class: 'vf-check', name: 'events', value: event, id }), ` ${event}`);
        })));
}

/** What a saved subscription needs next: with its secret when it is a new one, which is shown once. */
export type Saved = (hook: WebhookInfo, secret: string | null) => void;

export interface WebhookForm {
    element: HTMLElement;
    /** Edit a subscription, or a new one. */
    open(hook: WebhookInfo | null): void;
    /** Whether it is open with something typed or picked that is not saved. */
    isEdited(): boolean;
    /** The events there are to choose from. */
    setCatalogue(events: string[]): void;
}

export function webhookForm(options: WebhooksOptions, saved: Saved): WebhookForm {
    let catalogue: string[] = [];
    let editing: WebhookInfo | null = null;
    /** Each opening: what was saved of the one before does not close this one. */
    const openings = latest();

    const feedback = h('span', { class: 'vf-muted', 'aria-live': 'polite' });
    const name = h('input', { class: 'vf-input', name: 'name', maxlength: '120', autocomplete: 'off', placeholder: 'e.g. Review notifications' });
    const url = h('input', {
        class: 'vf-input', name: 'url', type: 'url', required: true, autocomplete: 'off', placeholder: 'https://receiver.example/hooks/visiofirm',
    });
    const enabled = h('input', { type: 'checkbox', name: 'enabled', 'aria-label': 'Subscription enabled', checked: true });
    const every = h('input', { type: 'checkbox', class: 'vf-check', name: 'events', value: '*', id: 'vh-every' });
    const events = h('div', { class: 'vh-events' });
    const boxes = (): HTMLInputElement[] => queryAll<HTMLInputElement>('input[type="checkbox"]', events);
    const save = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary' }, 'Save subscription');
    // Under the settings section's own heading, or straight under the console page's.
    const title = h(options.scope === 'project' ? 'h3' : 'h2', { class: 'vh-form__title' }, 'New subscription');
    const form = h('form', { class: 'vf-form vf-form--plain vh-form', hidden: true, novalidate: true },
        title,
        h('div', { class: 'vh-form__grid' }, h('label', {}, 'Name', name), h('label', {}, 'URL', url)),
        h('fieldset', { class: 'vh-events-field' }, h('legend', {}, 'Events'),
            h('label', { class: 'vh-check', for: 'vh-every' }, every, ' Every event'), events),
        h('div', { class: 'vh-form__row' },
            h('label', { class: 'vh-switch-row' }, h('span', {}, 'Enabled'), h('span', { class: 'vf-switch' }, enabled, h('span', {}))),
            h('span', { class: 'vh-spacer' }),
            save, h('button', { type: 'button', class: 'vf-btn', 'data-action': 'cancel-form', onclick: () => { form.hidden = true; } }, 'Cancel'),
            feedback));

    every.addEventListener('change', () => { if (every.checked) for (const box of boxes()) box.checked = false; });
    events.addEventListener('change', ({ target }) => {
        if (target instanceof HTMLInputElement && target.checked) every.checked = false;
    });

    /** The events to choose from, the patterns that only `chosen` has first. */
    function showEvents(chosen: readonly string[]): void {
        const custom = chosen.filter((event) => event !== '*' && !catalogue.includes(event));
        events.replaceChildren(...[
            eventGroup('Custom patterns', custom, 'vh-cp', ' vh-custom-group'),
            ...[...GROUPS.map(([group]) => group), OTHER].map((group) =>
                eventGroup(group, catalogue.filter((event) => groupOf(event) === group), 'vh-ev')),
        ].filter((group) => group !== null));
        every.checked = chosen.includes('*');
        for (const box of boxes()) box.checked = chosen.includes(box.value);
    }

    const read = () => ({
        name: name.value.trim(), url: url.value.trim(), enabled: enabled.checked,
        events: every.checked ? ['*'] : boxes().filter((box) => box.checked).map((box) => box.value),
    });
    /** What it held when it was opened. */
    let before = '';

    async function submit(): Promise<void> {
        const json = read();
        if (!json.events.length) {
            feedback.textContent = 'Choose at least one event, or “Every event”.';
            return;
        }
        const isLatest = openings.watch();
        try {
            if (editing) {
                saved(await request<WebhookInfo>('PATCH', `/webhooks/${editing.id}`, { json }), null);
                notify({ tone: 'ok', title: 'Subscription saved' });
            } else {
                const owner = options.scope === 'project' ? { project: options.project } : { org: options.org };
                const made = await request<WebhookInfo & { secret: string }>('POST', '/webhooks', { json: { ...json, ...owner } });
                saved(made, made.secret);
                notify({ tone: 'ok', title: 'Subscription created', body: 'Copy its signing secret now; it is shown once.' });
            }
            if (isLatest()) form.hidden = true;
        } catch (error) {
            notifyError('Could not save the subscription', error);
            if (isLatest()) feedback.textContent = errorText(error);
        }
    }
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        void whileBusy(save, submit);
    });

    return {
        element: form,
        isEdited: () => !form.hidden && JSON.stringify(read()) !== before,
        setCatalogue(all) { catalogue = all; },
        open(hook) {
            openings.begin();
            editing = hook;
            title.textContent = hook ? `Edit subscription · ${titleOf(hook)}` : 'New subscription';
            name.value = hook?.name ?? '';
            url.value = hook?.url ?? '';
            enabled.checked = hook?.enabled ?? true;
            showEvents(hook?.events ?? ['*']);
            before = JSON.stringify(read());
            feedback.textContent = '';
            form.hidden = false;
            name.focus();
        },
    };
}
