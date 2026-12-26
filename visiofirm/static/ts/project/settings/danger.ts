/** The Danger zone: what changes or ends the whole project, each after a dialog that says what it does. */
import { call } from '../../core/api.js';
import { errorText, flash, h, queryAll, requireId, requireQuery } from '../../core/dom.js';
import { latest } from '../../core/latest.js';
import type { Organisation } from '../../core/types.js';
import { initSelects } from '../../ui/select.js';
import { notifyError } from '../../ui/tray.js';
import { hasUnsaved, leaveFor } from './cards.js';
import { base, opened, type ProjectSettings } from './state.js';
import type { Confirmation } from './taskList.js';

interface DangerAction extends Omit<Confirmation, 'run'> {
    /** Extra fields; `run` reads them. */
    fields?(): Promise<HTMLElement[]>;
    /** The project's name must be typed to confirm. */
    typeName?: boolean;
    /** Answers with the page to go on to; null when this one shows what was done. */
    run(form: FormData): Promise<string | null>;
    /** This page stays open: nothing typed in it is lost. */
    stays?: boolean;
}

const withMessage = (path: string, message: string): string => `${path}?${new URLSearchParams({ flash: 'success', message }).toString()}`;
const reloadWith = (message: string): string => withMessage(location.pathname, message);

async function transferFields(): Promise<HTMLElement[]> {
    const orgs = (await call<Organisation[]>('GET', '/orgs')).filter((org) => org.role === 'owner' && org.slug !== opened.org);
    const target = h('select', { name: 'target', class: 'vf-select', 'aria-label': 'Transfer to' },
        ...orgs.map((org) => h('option', { value: `org:${org.slug}` }, org.personal ? `${org.name} (your workspace)` : org.name)),
        h('option', { value: 'user' }, 'Another person…'));
    const person = h('input', { name: 'user', class: 'vf-input', placeholder: 'Their username or email', 'aria-label': 'Person' });
    const showPerson = (): void => { person.hidden = target.value !== 'user'; };
    target.addEventListener('change', showPerson);
    showPerson();
    return [h('label', {}, 'Transfer to', target), person];
}

let { visibility } = opened;
/** The card says who sees the project now, and its button offers the other. */
function showVisibility(now: ProjectSettings['visibility']): void {
    visibility = now;
    requireId('visibility-text').textContent = now === 'private'
        ? `Private: only the person who created it and the owners of ${opened.org_name} see it.`
        : `Every member of ${opened.org_name} sees it, with their role.`;
    requireQuery('.vf-danger [data-action="visibility"]').textContent = (now === 'private' ? makeVisible : makePrivate).title;
}

const makeVisible: DangerAction = {
    title: 'Make visible to the workspace',
    text: `Every member of ${opened.org_name} will see this project, with their role.`,
    confirm: 'Make visible',
    stays: true,
    run: async () => {
        await call('PUT', `${base}/visibility`, { visibility: 'organisation' });
        showVisibility('organisation');
        return null;
    },
};

const makePrivate: DangerAction = {
    title: 'Make private',
    text: `Only the person who created this project and the owners of ${opened.org_name} will see it. Other members lose access at once.`,
    confirm: 'Make private',
    stays: true,
    run: async () => {
        await call('PUT', `${base}/visibility`, { visibility: 'private' });
        showVisibility('private');
        return null;
    },
};

/** Each action, by the `data-action` of its button. */
const ACTIONS: Record<string, DangerAction> = {
    get visibility() { return visibility === 'private' ? makeVisible : makePrivate; },
    transfer: {
        title: 'Transfer ownership',
        text: 'Choose where the project goes. If it goes to someone else\'s workspace, you lose access to it.',
        confirm: 'Transfer',
        typeName: true,
        fields: transferFields,
        run: async (form) => {
            const target = String(form.get('target'));
            const body = target === 'user' ? { user: String(form.get('user')).trim() } : { org: target.slice('org:'.length) };
            const moved = await call<{ org_name: string }>('POST', `${base}/transfer`, body);
            return withMessage('/dashboard/', `${opened.name} now belongs to ${moved.org_name}.`);
        },
    },
    archive: {
        title: 'Archive this project',
        text: 'It becomes read-only for everyone and leaves the dashboard (find it under Archived). Nothing is deleted.',
        confirm: 'Archive',
        run: async () => {
            await call('POST', `${base}/archive`);
            return reloadWith('The project is archived.');
        },
    },
    unarchive: {
        title: 'Unarchive this project',
        text: 'It becomes writable again and returns to the dashboard.',
        confirm: 'Unarchive',
        run: async () => {
            await call('POST', `${base}/unarchive`);
            return reloadWith('The project is active again.');
        },
    },
    delete: {
        title: 'Delete this project',
        text: 'Its images, videos, annotations and history are removed for everyone. This cannot be undone.',
        confirm: 'Delete this project',
        typeName: true,
        run: async () => {
            await call('DELETE', base);
            return withMessage('/dashboard/', `${opened.name} was deleted.`);
        },
    },
};

/** The action the dialog is about: null before the first. */
let asked: DangerAction | null = null;
/** Fields that come once another action was asked for are not shown. */
const questions = latest();

function nameField(): HTMLElement {
    const typed = h('input', {
        name: 'confirm_name', class: 'vf-input', autocomplete: 'off', required: true,
        pattern: opened.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'aria-label': 'Project name',
    });
    return h('label', {}, h('span', {}, 'Type ', h('strong', {}, opened.name), ' to confirm'), typed);
}

/** Ask before `action`, and run it when that is confirmed. */
export async function askFirst(action: DangerAction): Promise<void> {
    const isLatest = questions.begin();
    let fields: HTMLElement[] = [];
    try {
        fields = await action.fields?.() ?? [];
    } catch (error) {
        if (isLatest()) notifyError(`${action.title}: could not be asked`, error, { retry: () => void askFirst(action) });
        return;
    }
    if (!isLatest()) return;
    asked = action;
    if (action.typeName) fields.push(nameField());
    if (!action.stays && hasUnsaved()) {
        fields.unshift(h('p', { class: 'vf-flash vf-flash-note' }, 'What you changed on this page and have not saved will be lost.'));
    }
    requireId('danger-dialog-title').textContent = action.title;
    requireId('danger-dialog-text').textContent = action.text;
    requireId('danger-dialog-feedback').replaceChildren();
    requireId('danger-dialog-fields').replaceChildren(...fields);
    initSelects(requireId('danger-dialog-fields'));
    requireId('danger-confirm').textContent = action.confirm;
    requireId<HTMLDialogElement>('danger-dialog').showModal();
}

export function initDanger(): void {
    const dialog = requireId<HTMLDialogElement>('danger-dialog');
    const form = requireId<HTMLFormElement>('danger-form');
    const confirm = requireId<HTMLButtonElement>('danger-confirm');
    const cancel = requireId<HTMLButtonElement>('danger-cancel');
    for (const button of queryAll<HTMLButtonElement>('.vf-danger [data-action]')) {
        const name = button.dataset.action ?? '';
        if (!ACTIONS[name]) throw new Error(`No such action: ${name}`);
        button.addEventListener('click', () => void askFirst(ACTIONS[name]));
    }
    cancel.addEventListener('click', () => dialog.close());
    // What runs cannot be taken back: the dialog stays until it is known how it went.
    dialog.addEventListener('cancel', (event) => { if (confirm.disabled) event.preventDefault(); });
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        const action = asked;
        if (!action) return;
        confirm.disabled = cancel.disabled = true;
        action.run(new FormData(form)).then((next) => {
            // Its buttons stay off when the page is on its way out.
            if (next !== null) {
                leaveFor(next);
                return;
            }
            confirm.disabled = cancel.disabled = false;
            dialog.close();
        }, (error: unknown) => {
            if (dialog.open) flash(requireId('danger-dialog-feedback'), errorText(error), 'error');
            else notifyError(action.title, error);
            confirm.disabled = cancel.disabled = false;
        });
    });
}
