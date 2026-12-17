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
import { asPercent, bindSlider } from './slider.js';
import { initTaskSettings, reloadTaskSettings } from './projectTasks.js';
import { initProjectSchema, refreshProjectSchema } from './projectSchema.js';
import type { ClassSchema, Media, Organisation, ProjectTask } from './types.js';
import { colourButton } from './ui/colour.js';
import { openClassSchemaEditor } from './classSchemaEditor.js';
import { vfConfirm } from './ui/dialog.js';
import { initSelects } from './ui/select.js';
import { initSteppers } from './ui/stepper.js';
import { mountWebhooks } from './webhooks.js';

interface ProjectSettings {
    project: string;
    name: string;
    media: Media;
    classes: string[];
    annotation_style: unknown;
    org: string;
    org_name: string;
    role: string;
    visibility: 'organisation' | 'private';
    archived: boolean;
    workflow: WorkflowSettings;
}

/** A shared project's team workflow; see visiofirm/schemas.py. */
interface WorkflowSettings {
    overlap: number;
    review: 'off' | 'all' | 'sample';
    review_sample: number;
    self_review: boolean;
    skip: 'requeue' | 'others' | 'ignore';
    skip_comment: boolean;
    reject: 'same' | 'others' | 'none';
    task_limit: number | null;
}

let settings = readConfig<ProjectSettings>('project-settings');
const base = `/projects/${encodeURIComponent(settings.project)}`;
let style: StyleConfig = normalizeStyleConfig(settings.annotation_style, settings.classes);
/** The project's tasks; the classes card edits one at a time. */
let tasks: ProjectTask[] = [];
/** Whose classes the card shows: none named means the first task's. */
let classTask: string | null = null;

/** A class route, for the task whose classes the card shows. */
function classPath(path: string, query: Record<string, string> = {}): string {
    const params = new URLSearchParams(query);
    if (classTask) params.set('task', classTask);
    const search = params.toString();
    return `${base}${path}${search ? `?${search}` : ''}`;
}

/** Every task's classes, for their colours: a label keeps its colour in every task. */
function allClasses(): string[] {
    return tasks.length ? [...new Set(tasks.flatMap(task => task.classes))] : settings.classes;
}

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
        const title = query('.vf-settings-nav__title');
        title.textContent = settings.name;
        title.dataset.tip = settings.name;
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
        tasks = tasks.map(task => (task.key === (classTask ?? tasks[0]?.key) ? { ...task, classes } : task));
        style = normalizeStyleConfig(fresh.annotation_style, allClasses());
        renderClasses();
        renderLayout();
        // And in the builder: it saves the whole schema, and with the old classes in hand would take this back.
        void reloadTaskSettings();
        flash(feedback, done, 'ok');
    } catch (error) {
        flash(feedback, errorText(error), 'error');
    }
}

function moveClass(index: number, by: number): void {
    const order = [...settings.classes];
    const [moved] = order.splice(index, 1);
    order.splice(index + by, 0, moved);
    void changeClasses(call<string[]>('PUT', classPath('/classes'), { classes: order }), 'Order saved.');
}

async function renameClass(from: string, to: string): Promise<void> {
    const target = to.trim();
    if (!target || target === from) return;
    const path = `/classes/${encodeURIComponent(from)}`;
    if (settings.classes.includes(target)) {
        const merge = await vfConfirm({
            title: `Merge “${from}” into “${target}”?`,
            body: `“${target}” exists already. Every “${from}” annotation becomes “${target}”.`,
            confirm: 'Merge',
        });
        if (!merge) {
            renderClasses();
            return;
        }
        void changeClasses(call<ClassChange>('POST', classPath('/classes/merge'), { sources: [from], target }),
                           `Merged "${from}" into "${target}".`);
        return;
    }
    void changeClasses(call<ClassChange>('POST', classPath(`${path}/rename`), { new_name: target }),
                       `Renamed to "${target}".`);
}

async function deleteClass(name: string): Promise<void> {
    const path = `/classes/${encodeURIComponent(name)}`;
    const usage = await call<{ changed: number }>('DELETE', classPath(path, { dry_run: 'true' }));
    const sure = await vfConfirm({
        title: `Delete “${name}”?`,
        body: usage.changed ? `The ${plural(usage.changed, 'annotation')} using it go too.` : 'Nothing uses it yet.',
        confirm: 'Delete', danger: true,
    });
    if (!sure) return;
    void changeClasses(call<ClassChange>('DELETE', classPath(path, { delete_annotations: 'true' })),
                       `Deleted "${name}".`);
}

function classRow(name: string, index: number): HTMLElement {
    const count = settings.classes.length;
    const input = h('input', { class: 'vf-input vf-class-list__name', value: name, 'aria-label': `Rename ${name}` });
    input.addEventListener('change', () => void renameClass(name, input.value));
    input.addEventListener('keydown', (event) => { if (event.key === 'Enter') input.blur(); });
    const button = (icon: string, label: string, act: () => void, disabled = false) => h('button', {
        type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', 'data-tip': label, 'aria-label': label,
        disabled, onclick: act,
    }, h('i', { class: `fa-solid ${icon}`, 'aria-hidden': 'true' }));
    const swatch = h('span', { class: 'vf-swatch' });
    swatch.style.background = classColour(name);
    const task = tasks.find(candidate => candidate.key === (classTask ?? tasks[0]?.key));
    const schemaButton = button('fa-sliders', `Edit attributes and skeleton for ${name}`, () => {
        if (!task) return;
        openClassSchemaEditor({
            project: settings.project,
            taskKey: task.key,
            taskType: task.type,
            media: settings.media,
            className: name,
            schema: task.class_schemas?.[name] ?? { name, attributes: [], skeleton: null },
            onSaved: (saved: ClassSchema) => {
                task.class_schemas = { ...(task.class_schemas ?? {}), [name]: saved };
                renderClasses();
                savedNote(requireId('classes-feedback'));
                void refreshProjectSchema();
            },
        });
    });
    return h('li', { 'data-class': name },
        h('span', { class: 'vf-class-list__index' }, String(index + 1)), swatch, input,
        schemaButton,
        button('fa-arrow-up', `Move ${name} up`, () => moveClass(index, -1), index === 0),
        button('fa-arrow-down', `Move ${name} down`, () => moveClass(index, 1), index === count - 1),
        button('fa-trash', `Delete ${name}`, () => { void deleteClass(name); }));
}

function renderClasses(): void {
    setCurrentStyleConfig(style, allClasses());
    requireId('class-list').replaceChildren(...settings.classes.map(classRow));
    // Several tasks: pick whose classes to edit.
    const picker = requireId('class-task');
    picker.hidden = tasks.length < 2;
    const shown = classTask ?? tasks[0]?.key;
    picker.replaceChildren(...(tasks.length < 2 ? [] : tasks.map(task => h('button', {
        type: 'button', class: `view-switch-btn${task.key === shown ? ' active' : ''}`,
        'aria-pressed': String(task.key === shown),
        onclick: () => {
            classTask = task.key;
            settings = { ...settings, classes: task.classes };
            renderClasses();
        },
    }, task.name))));
}

const addForm = requireId<HTMLFormElement>('class-add');
addForm.addEventListener('submit', (event) => {
    event.preventDefault();
    const field = query<HTMLInputElement>('input', addForm);
    const classes = field.value.split(',').map(c => c.trim()).filter(Boolean);
    void changeClasses(call<ClassChange>('POST', classPath('/classes'), { classes }), 'Classes added.').then(() => {
        field.value = '';
    });
});

// ---------------------------------------------------------------------- layout
function numberField(label: string, value: number | undefined, min: number, max: number, step: number,
                     placeholder: string, set: (value: number | undefined) => void): HTMLInputElement {
    const input = h('input', {
        type: 'text', 'data-stepper': 'sm', min: String(min), max: String(max), step: String(step),
        placeholder, 'aria-label': label,
    });
    if (value !== undefined) input.value = String(value);
    input.addEventListener('change', () => set(input.value === '' ? undefined : Number(input.value)));
    return input;
}

function modeSelect(label: string, value: RenderMode | undefined, inherit: string | null,
                    set: (value: RenderMode | undefined) => void): HTMLSelectElement {
    const select = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': label });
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
    requireId('layout-classes').replaceChildren(...allClasses().map((name, index) => {
        const own: ClassStyle = style.classes[name];
        const colour = colourButton({
            label: `${name} colour`, value: own.stroke_color ?? defaultClassColour(index),
            onChange: (hex) => { own.stroke_color = hex; },
        });
        const reset = h('button', {
            type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', 'data-tip': 'Back to the defaults',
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
    for (const id of ['layout-defaults', 'layout-classes']) {
        initSelects(requireId(id));
        initSteppers(requireId(id));
    }
}

requireId('layout-save').addEventListener('click', async () => {
    const feedback = requireId('layout-feedback');
    try {
        const shownClasses = settings.classes;
        settings = { ...await call<ProjectSettings>('PATCH', `${base}/settings`, { annotation_style: style }),
                     classes: shownClasses };
        style = normalizeStyleConfig(settings.annotation_style, allClasses());
        renderClasses();
        renderLayout();
        savedNote(feedback);
    } catch (error) {
        feedback.textContent = errorText(error);
    }
});

// --------------------------------------------------------------- pre-annotation
const preannotation = requireId<HTMLFormElement>('preannotation-form');
initSelects(preannotation);
preannotation.querySelectorAll<HTMLInputElement>('.vf-slider').forEach((input) => {
    bindSlider(input, query('output', input.parentElement ?? preannotation), asPercent);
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
                reveal: String(form.get('reveal') ?? 'always'),
            },
        });
        savedNote(feedback);
    } catch (error) {
        feedback.textContent = errorText(error);
    }
});

// ------------------------------------------------------------ several annotators
// Only a shared project has the card: a personal one has a single annotator.
const annotators = document.getElementById('annotators-form');
annotators?.addEventListener('change', async (event) => {
    const feedback = requireId('annotators-feedback');
    try {
        await call('PATCH', `${base}/settings`, { annotators: { blind: (event.target as HTMLInputElement).checked } });
        savedNote(feedback);
    } catch (error) {
        feedback.textContent = errorText(error);
    }
});

// --------------------------------------------------------------- team workflow
const workflowForm = document.getElementById('workflow-form');
if (workflowForm instanceof HTMLFormElement) {
    const choices: Record<string, string> = {
        review: settings.workflow.review, skip: settings.workflow.skip, reject: settings.workflow.reject,
    };
    const showChoices = () => {
        for (const group of workflowForm.querySelectorAll<HTMLElement>('[data-field]')) {
            for (const button of group.querySelectorAll<HTMLElement>('[data-value]')) {
                button.classList.toggle('is-active', button.dataset.value === choices[group.dataset.field ?? '']);
            }
        }
        for (const row of workflowForm.querySelectorAll<HTMLElement>('[data-shown-when]')) {
            const [field, value] = (row.dataset.shownWhen ?? '').split('=');
            row.hidden = choices[field] !== value;
        }
    };
    for (const group of workflowForm.querySelectorAll<HTMLElement>('[data-field]')) {
        for (const button of group.querySelectorAll<HTMLElement>('[data-value]')) {
            button.addEventListener('click', () => {
                choices[group.dataset.field ?? ''] = button.dataset.value ?? '';
                showChoices();
            });
        }
    }
    workflowForm.querySelectorAll<HTMLInputElement>('.vf-slider').forEach((input) => {
        bindSlider(input, query('output', input.parentElement ?? workflowForm),
                   input.name === 'review_sample' ? (value) => `${value}%` : String);
    });
    showChoices();
    workflowForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        const feedback = requireId('workflow-feedback');
        const form = new FormData(workflowForm);
        const limit = String(form.get('task_limit') ?? '').trim();
        const workflow: WorkflowSettings = {
            overlap: Number(form.get('overlap') ?? 1),
            review: choices.review as WorkflowSettings['review'],
            review_sample: Number(form.get('review_sample')),
            self_review: form.has('self_review'),
            skip: choices.skip as WorkflowSettings['skip'],
            skip_comment: form.has('skip_comment'),
            reject: choices.reject as WorkflowSettings['reject'],
            task_limit: limit ? Number(limit) : null,
        };
        try {
            settings = await call<ProjectSettings>('PATCH', `${base}/settings`, { workflow });
            savedNote(feedback);
        } catch (error) {
            feedback.textContent = errorText(error);
        }
    });
}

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
            const target = h('select', { name: 'target', class: 'vf-select', 'aria-label': 'Transfer to' },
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
    initSelects(requireId('danger-dialog-fields'));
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
const writer = !requireId<HTMLFieldSetElement>('task-list').closest('fieldset')?.disabled;
void initTaskSettings({
    project: settings.project,
    media: settings.media,
    writer,
    askFirst: (action) => { void openDanger(action); },
    changed: (live) => {
        tasks = live;
        if (!tasks.some(task => task.key === classTask)) classTask = null;
        settings = { ...settings, classes: tasks.find(task => task.key === (classTask ?? tasks[0]?.key))?.classes ?? [] };
        style = normalizeStyleConfig(settings.annotation_style, allClasses());
        renderClasses();
        renderLayout();
        void refreshProjectSchema();
    },
});
void initProjectSchema({
    project: settings.project,
    media: settings.media,
    writer,
    onSaved: () => { void reloadTaskSettings(); },
});
void mountWebhooks(requireId('webhooks-panel'), {
    scope: 'project',
    project: settings.project,
    writer,
});
