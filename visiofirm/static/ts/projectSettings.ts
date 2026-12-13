/**
 * A project's settings page: general details, classes, annotation layout,
 * pre-annotation defaults and the Danger zone.
 *
 * Everything goes through ``/api/v1/projects/{name}``: the page holds no rule
 * the API does not also enforce.
 */

import { call } from './assistantApi.js';
import {
    classColour, defaultClassColour, isRenderMode, normalizeStyleConfig, RENDER_MODES, setCurrentStyleConfig,
    type ClassStyle, type RenderMode, type StyleConfig,
} from './annotationStyles.js';
import { errorText, flash, h, plural, query, readConfig, requireId } from './dom.js';
import type { Organisation } from './types.js';

interface ProjectSettings {
    project: string;
    name: string;
    classes: string[];
    annotation_style: unknown;
    org: string;
    org_name: string;
    role: string;
    visibility: 'organisation' | 'private';
    archived: boolean;
}

let settings = readConfig<ProjectSettings>('project-settings');
const base = `/projects/${encodeURIComponent(settings.project)}`;
let style: StyleConfig = normalizeStyleConfig(settings.annotation_style, settings.classes);

const RENDER_LABEL: Record<RenderMode, string> = { outline: 'Outline', fill: 'Fill', outline_fill: 'Outline and fill' };

function savedNote(target: HTMLElement, text = 'Saved'): void {
    target.textContent = text;
    window.setTimeout(() => { if (target.textContent === text) target.textContent = ''; }, 2500);
}

// --------------------------------------------------------------------- general
const general = requireId<HTMLFormElement>('general-form');
general.addEventListener('submit', async (event) => {
    event.preventDefault();
    const feedback = requireId('general-feedback');
    const form = new FormData(general);
    const changes: Record<string, string> = {
        name: String(form.get('name')),
        description: String(form.get('description')),
        labeling_guide: String(form.get('labeling_guide')),
    };
    try {
        settings = await call<ProjectSettings>('PATCH', `${base}/settings`, changes);
        query('.vf-settings-nav__title').textContent = settings.name;
        savedNote(feedback);
    } catch (error) {
        feedback.textContent = errorText(error);
    }
});

// --------------------------------------------------------------------- classes
interface ClassChange { classes: string[] }

/** Run a class edit, then redraw the lists from the server's answer. */
async function changeClasses(request: Promise<ClassChange | string[]>, done: string): Promise<void> {
    const feedback = requireId('classes-feedback');
    try {
        const result = await request;
        const classes = Array.isArray(result) ? result : result.classes;
        const fresh = await call<ProjectSettings>('GET', `${base}/settings`);
        settings = { ...settings, classes, annotation_style: fresh.annotation_style };
        style = normalizeStyleConfig(fresh.annotation_style, classes);
        renderClasses();
        renderLayout();
        flash(feedback, done, 'ok');
    } catch (error) {
        flash(feedback, errorText(error), 'error');
    }
}

function moveClass(index: number, by: number): void {
    const order = [...settings.classes];
    const [moved] = order.splice(index, 1);
    order.splice(index + by, 0, moved);
    void changeClasses(call<string[]>('PUT', `${base}/classes`, { classes: order }), 'Order saved.');
}

function renameClass(from: string, to: string): void {
    const target = to.trim();
    if (!target || target === from) return;
    const path = `${base}/classes/${encodeURIComponent(from)}`;
    if (settings.classes.includes(target)) {
        if (!confirm(`"${target}" exists already. Merge "${from}" into it? Every "${from}" annotation becomes "${target}".`)) {
            renderClasses();
            return;
        }
        void changeClasses(call<ClassChange>('POST', `${base}/classes/merge`, { sources: [from], target }),
                           `Merged "${from}" into "${target}".`);
        return;
    }
    void changeClasses(call<ClassChange>('POST', `${path}/rename`, { new_name: target }), `Renamed to "${target}".`);
}

async function deleteClass(name: string): Promise<void> {
    const path = `${base}/classes/${encodeURIComponent(name)}`;
    const usage = await call<{ changed: number }>('DELETE', `${path}?dry_run=true`);
    const message = usage.changed
        ? `Delete "${name}" and the ${plural(usage.changed, 'annotation')} using it?`
        : `Delete "${name}"? Nothing uses it yet.`;
    if (!confirm(message)) return;
    void changeClasses(call<ClassChange>('DELETE', `${path}?delete_annotations=true`), `Deleted "${name}".`);
}

function classRow(name: string, index: number): HTMLElement {
    const count = settings.classes.length;
    const input = h('input', { class: 'vf-input vf-class-list__name', value: name, 'aria-label': `Rename ${name}` });
    input.addEventListener('change', () => renameClass(name, input.value));
    input.addEventListener('keydown', (event) => { if (event.key === 'Enter') input.blur(); });
    const button = (icon: string, label: string, act: () => void, disabled = false) => h('button', {
        type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', title: label, 'aria-label': label,
        disabled, onclick: act,
    }, h('i', { class: `fa-solid ${icon}`, 'aria-hidden': 'true' }));
    const swatch = h('span', { class: 'vf-swatch' });
    swatch.style.background = classColour(name);
    return h('li', { 'data-class': name },
        h('span', { class: 'vf-class-list__index' }, String(index + 1)), swatch, input,
        button('fa-arrow-up', `Move ${name} up`, () => moveClass(index, -1), index === 0),
        button('fa-arrow-down', `Move ${name} down`, () => moveClass(index, 1), index === count - 1),
        button('fa-trash', `Delete ${name}`, () => { void deleteClass(name); }));
}

function renderClasses(): void {
    setCurrentStyleConfig(style, settings.classes);
    requireId('class-list').replaceChildren(...settings.classes.map(classRow));
}

const addForm = requireId<HTMLFormElement>('class-add');
addForm.addEventListener('submit', (event) => {
    event.preventDefault();
    const field = query<HTMLInputElement>('input', addForm);
    const classes = field.value.split(',').map(c => c.trim()).filter(Boolean);
    void changeClasses(call<ClassChange>('POST', `${base}/classes`, { classes }), 'Classes added.').then(() => {
        field.value = '';
    });
});

// ---------------------------------------------------------------------- layout
function numberField(label: string, value: number | undefined, min: number, max: number, step: number,
                     placeholder: string, set: (value: number | undefined) => void): HTMLInputElement {
    const input = h('input', {
        type: 'number', class: 'vf-input', min: String(min), max: String(max), step: String(step),
        placeholder, 'aria-label': label,
    });
    if (value !== undefined) input.value = String(value);
    input.addEventListener('change', () => set(input.value === '' ? undefined : Number(input.value)));
    return input;
}

function modeSelect(label: string, value: RenderMode | undefined, inherit: string | null,
                    set: (value: RenderMode | undefined) => void): HTMLSelectElement {
    const select = h('select', { class: 'vf-input', 'aria-label': label });
    if (inherit !== null) select.append(h('option', { value: '' }, inherit));
    for (const mode of RENDER_MODES) select.append(h('option', { value: mode }, RENDER_LABEL[mode]));
    select.value = value ?? '';
    select.addEventListener('change', () => set(isRenderMode(select.value) ? select.value : undefined));
    return select;
}

function labelled(text: string, control: HTMLElement): HTMLElement {
    return h('label', {}, text, control);
}

function renderLayout(): void {
    const d = style.defaults;
    requireId('layout-defaults').replaceChildren(
        labelled('Draw', modeSelect('Draw', d.render_mode, null, (v) => { if (v) d.render_mode = v; })),
        labelled('Line width', numberField('Line width', d.stroke_width, 1, 24, 0.5, '',
                                           (v) => { d.stroke_width = v ?? 2; })),
        labelled('Fill opacity', numberField('Fill opacity', d.fill_opacity, 0, 1, 0.05, '',
                                             (v) => { d.fill_opacity = v ?? 0.16; })),
        labelled('Selected line width', numberField('Selected line width', style.selected.stroke_width, 1, 24, 0.5, '',
                                                    (v) => { style.selected.stroke_width = v ?? 3; })),
        labelled('Prediction fill opacity', numberField('Prediction fill opacity', style.preannotation.fill_opacity,
                                                        0, 1, 0.05, '', (v) => { style.preannotation.fill_opacity = v ?? 0.08; })),
    );
    requireId('layout-classes').replaceChildren(...settings.classes.map((name, index) => {
        const own: ClassStyle = style.classes[name];
        const colour = h('input', { type: 'color', value: own.stroke_color ?? defaultClassColour(index), 'aria-label': `${name} colour` });
        colour.addEventListener('input', () => { own.stroke_color = colour.value; });
        const reset = h('button', {
            type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', title: 'Back to the defaults',
            onclick: () => { style.classes[name] = {}; renderLayout(); },
        }, 'Reset');
        return h('tr', { 'data-class': name },
            h('td', {}, name),
            h('td', {}, colour),
            h('td', {}, numberField(`${name} line width`, own.stroke_width, 1, 24, 0.5, String(d.stroke_width),
                                    (v) => { own.stroke_width = v; })),
            h('td', {}, numberField(`${name} fill opacity`, own.fill_opacity, 0, 1, 0.05, String(d.fill_opacity),
                                    (v) => { own.fill_opacity = v; })),
            h('td', {}, modeSelect(`${name} draw`, own.render_mode, 'Default', (v) => { own.render_mode = v; })),
            h('td', {}, reset));
    }));
}

requireId('layout-save').addEventListener('click', async () => {
    const feedback = requireId('layout-feedback');
    try {
        settings = await call<ProjectSettings>('PATCH', `${base}/settings`, { annotation_style: style });
        style = normalizeStyleConfig(settings.annotation_style, settings.classes);
        renderClasses();
        renderLayout();
        savedNote(feedback);
    } catch (error) {
        feedback.textContent = errorText(error);
    }
});

// --------------------------------------------------------------- pre-annotation
const preannotation = requireId<HTMLFormElement>('preannotation-form');
preannotation.querySelectorAll<HTMLInputElement>('input[type=range]').forEach((input) => {
    const output = query('output', input.parentElement ?? preannotation);
    const show = () => { output.textContent = `${Math.round(Number(input.value) * 100)}%`; };
    input.addEventListener('input', show);
    show();
});
preannotation.addEventListener('submit', async (event) => {
    event.preventDefault();
    const feedback = requireId('preannotation-feedback');
    const form = new FormData(preannotation);
    try {
        await call('PATCH', `${base}/settings`, {
            preannotation: {
                box_threshold: Number(form.get('box_threshold')),
                review_threshold: Number(form.get('review_threshold')),
            },
        });
        savedNote(feedback);
    } catch (error) {
        feedback.textContent = errorText(error);
    }
});

// ----------------------------------------------------------------- danger zone
interface DangerAction {
    title: string;
    text: string;
    confirm: string;
    /** Extra fields; ``run`` reads them. */
    fields?: () => Promise<HTMLElement[]>;
    /** The project's name must be typed to confirm. */
    typeName?: boolean;
    run: (form: FormData) => Promise<string>;
}

const reloadWith = (message: string) =>
    `${location.pathname}?flash=success&message=${encodeURIComponent(message)}`;

const ACTIONS: Record<string, DangerAction> = {
    visibility: settings.visibility === 'private'
        ? {
            title: 'Make visible to the organisation',
            text: `Every member of ${settings.org_name} will see this project, with their role.`,
            confirm: 'Make visible',
            run: async () => {
                await call('PUT', `${base}/visibility`, { visibility: 'organisation' });
                return reloadWith('The project is visible to the organisation.');
            },
        }
        : {
            title: 'Make private',
            text: `Only the person who created this project and the owners of ${settings.org_name} will see it. `
                + 'Other members lose access at once.',
            confirm: 'Make private',
            run: async () => {
                await call('PUT', `${base}/visibility`, { visibility: 'private' });
                return reloadWith('The project is private.');
            },
        },
    transfer: {
        title: 'Transfer ownership',
        text: 'Choose where the project goes. If it goes to someone else\'s workspace, you lose access to it.',
        confirm: 'Transfer',
        typeName: true,
        fields: async () => {
            const orgs = (await call<Organisation[]>('GET', '/orgs'))
                .filter(org => org.role === 'owner' && org.slug !== settings.org);
            const target = h('select', { name: 'target', class: 'vf-input', 'aria-label': 'Transfer to' },
                ...orgs.map(org => h('option', { value: `org:${org.slug}` },
                                     org.personal ? `${org.name} (your workspace)` : org.name)),
                h('option', { value: 'user' }, 'Another person…'));
            const person = h('input', { name: 'user', class: 'vf-input', placeholder: 'Their username or email', 'aria-label': 'Person' });
            const showPerson = () => { person.hidden = target.value !== 'user'; };
            target.addEventListener('change', showPerson);
            showPerson();
            return [labelled('Transfer to', target), person];
        },
        run: async (form) => {
            const target = String(form.get('target'));
            const body = target === 'user' ? { user: String(form.get('user')).trim() } : { org: target.slice(4) };
            const moved = await call<{ org_name: string }>('POST', `${base}/transfer`, body);
            return `/dashboard/?flash=success&message=${encodeURIComponent(`${settings.name} now belongs to ${moved.org_name}.`)}`;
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
            return `/dashboard/?flash=success&message=${encodeURIComponent(`${settings.name} was deleted.`)}`;
        },
    },
};

const dialog = requireId<HTMLDialogElement>('danger-dialog');
const dangerForm = requireId<HTMLFormElement>('danger-form');
let pending: DangerAction | null = null;

async function openDanger(action: DangerAction): Promise<void> {
    pending = action;
    requireId('danger-dialog-title').textContent = action.title;
    requireId('danger-dialog-text').textContent = action.text;
    requireId('danger-dialog-feedback').replaceChildren();
    const fields = action.fields ? await action.fields() : [];
    if (action.typeName) {
        const typed = h('input', { name: 'confirm_name', class: 'vf-input', autocomplete: 'off', required: true,
                                   pattern: settings.project.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'),
                                   'aria-label': 'Project name' });
        fields.push(h('label', {}, h('span', {}, 'Type ', h('strong', {}, settings.project), ' to confirm'), typed));
    }
    requireId('danger-dialog-fields').replaceChildren(...fields);
    requireId('danger-confirm').textContent = action.confirm;
    dialog.showModal();
}

document.querySelectorAll<HTMLButtonElement>('.vf-danger [data-action]').forEach((button) => {
    button.addEventListener('click', () => { void openDanger(ACTIONS[button.dataset.action ?? '']); });
});
requireId('danger-cancel').addEventListener('click', () => dialog.close());
dangerForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!pending) return;
    const confirmButton = requireId<HTMLButtonElement>('danger-confirm');
    confirmButton.disabled = true;
    try {
        location.href = await pending.run(new FormData(dangerForm));
    } catch (error) {
        flash(requireId('danger-dialog-feedback'), errorText(error), 'error');
        confirmButton.disabled = false;
    }
});

renderClasses();
renderLayout();
