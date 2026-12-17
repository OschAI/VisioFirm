/**
 * The project settings' Tasks card: the project's tasks, each with its type,
 * classes and export formats, and a type picker to add one.
 *
 * Everything goes through ``/api/v1/projects/{name}/tasks``; the rules (which
 * types can share a project, what an archived task keeps) are the server's.
 */

import { annotationTypeUI, taskKey } from './annotypes/registry.js';
import { api } from './api.js';
import { parseClasses } from './classPicker.js';
import { errorText, flash, h, requireId } from './dom.js';
import type { AnnotationTypeInfo, Media, ProjectTask } from './types.js';
import { keyCaps } from './ui/keyCaps.js';

/** A confirmation in the page's own dialog; ``run`` answers where to go next. */
export interface Confirmation {
    title: string;
    text: string;
    confirm: string;
    run: () => Promise<string>;
}

export interface TaskSettings {
    project: string;
    media: Media;
    /** May change the tasks: an owner or editor of a project not archived. */
    writer: boolean;
    askFirst(action: Confirmation): void;
    /** The tasks changed: the classes card follows. */
    changed(tasks: ProjectTask[]): void;
}

let page: TaskSettings;
let types: AnnotationTypeInfo[] = [];
let tasks: ProjectTask[] = [];

const feedback = () => requireId('tasks-feedback');
const back = (message: string) =>
    `${location.pathname}?flash=success&message=${encodeURIComponent(message)}#tasks`;

async function reload(): Promise<void> {
    tasks = await api.tasks.list(page.project, true);
    render();
    page.changed(tasks.filter(task => !task.archived));
}

async function act(request: Promise<unknown>, done: string): Promise<void> {
    try {
        await request;
        await reload();
        flash(feedback(), done, 'ok');
    } catch (error) {
        flash(feedback(), errorText(error), 'error');
    }
}

function info(key: string): AnnotationTypeInfo | undefined {
    return types.find(type => type.key === key);
}

/** The formats a task exports to on this project's media. */
function formats(task: ProjectTask): string[] {
    return Object.entries(info(task.type)?.export_formats ?? {})
        .filter(([, media]) => media.includes(page.media)).map(([name]) => name);
}

function summary(task: ProjectTask): string {
    const shown = task.classes.slice(0, 6).join(', ');
    const more = task.classes.length > 6 ? ` +${task.classes.length - 6}` : '';
    const scope = info(task.type)?.scope === 'item' ? ' · one per image' : '';
    return (shown ? `${shown}${more}` : 'No classes yet') + scope;
}

/** Swap a live task with its neighbour: one move, to the neighbour's place among every task, archived ones too. */
function move(index: number, by: number): void {
    const live = tasks.filter(task => !task.archived);
    const position = tasks.indexOf(live[index + by]);
    void act(api.tasks.update(page.project, live[index].key, { position }), 'Order saved.');
}

function remove(task: ProjectTask): void {
    page.askFirst({
        title: `Delete the ${task.name} task`,
        text: 'Its classes go with it. A task holding annotations cannot be deleted: archive it instead, '
            + 'which hides it and keeps its work.',
        confirm: 'Delete task',
        run: async () => {
            await api.tasks.remove(page.project, task.key);
            return back(`The ${task.name} task was deleted.`);
        },
    });
}

function row(task: ProjectTask, index: number, count: number): HTMLElement {
    const type = annotationTypeUI(task.type);
    const name = h('input', { class: 'vf-input', value: task.name, 'aria-label': `Rename ${task.name}` });
    name.disabled = !page.writer || task.archived;
    name.addEventListener('change', () => {
        const value = name.value.trim();
        if (value && value !== task.name) void act(api.tasks.update(page.project, task.key, { name: value }), 'Renamed.');
    });
    const button = (icon: string, label: string, run: () => void, disabled = false) => h('button', {
        type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', 'aria-label': label, 'data-tip': label,
        'data-tip-side': 'left', disabled: disabled || !page.writer, onclick: run,
    }, h('i', { class: `fa-solid ${icon}`, 'aria-hidden': 'true' }));
    const actions = task.archived
        ? [h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm', disabled: !page.writer,
            onclick: () => void act(api.tasks.update(page.project, task.key, { archived: false }), 'Restored.'),
        }, 'Restore')]
        : [
            button('fa-arrow-up', `Move ${task.name} up`, () => move(index, -1), index === 0),
            button('fa-arrow-down', `Move ${task.name} down`, () => move(index, 1), index === count - 1),
            button('fa-box-archive', `Archive ${task.name}`, () => void act(
                api.tasks.update(page.project, task.key, { archived: true }), 'Archived: its work is kept.'),
            count === 1),
            button('fa-trash', `Delete ${task.name}`, () => remove(task), count === 1),
        ];
    return h('li', { 'data-task': task.key, class: task.archived ? 'is-archived' : '' },
        h('i', { class: `vf-task__icon ${type.icon}`, 'aria-hidden': 'true' }),
        h('div', { class: 'vf-task__main' },
            h('div', { class: 'vf-task__name' }, name,
              h('span', { class: 'vf-task__type' }, info(task.type)?.label ?? task.type),
              task.archived ? h('span', { class: 'vf-task__type' }, 'Archived') : null),
            h('span', { class: 'vf-task__classes' }, summary(task))),
        h('span', { class: 'vf-task__formats' },
            ...formats(task).map(format => h('span', { class: 'vf-task__format' }, format.replace(/_/g, ' ')))),
        task.archived || index < 0 || index > 8 ? null : keyCaps(`alt+${index + 1}`),
        ...actions);
}

function render(): void {
    const live = tasks.filter(task => !task.archived);
    requireId('task-list').replaceChildren(
        ...live.map((task, index) => row(task, index, live.length)),
        ...tasks.filter(task => task.archived).map(task => row(task, -1, live.length)));
}

/** Why a type cannot join this project now, or null when it can. */
function unavailable(type: AnnotationTypeInfo): string | null {
    if (!type.media.includes(page.media)) {
        return type.media.includes('video') ? 'video projects' : `${type.media.join(', ')} projects`;
    }
    const live = tasks.filter(task => !task.archived);
    const alone = live.find(task => !info(task.type)?.shares.includes(page.media));
    if (alone) return `${info(alone.type)?.label ?? alone.type} keeps this project`;
    if (live.length && !type.shares.includes(page.media)) return 'its own project';
    return null;
}

function picker(): void {
    const box = requireId('task-picker');
    const chosen: { type: AnnotationTypeInfo | null } = { type: null };
    const name = h('input', { class: 'vf-input', placeholder: 'Task name', 'aria-label': 'Task name', required: true });
    const classes = h('input', { class: 'vf-input', placeholder: 'Classes, comma separated', 'aria-label': 'Classes' });
    const add = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary', disabled: true }, 'Add');
    const form = h('form', {}, name, classes, add);
    form.hidden = true;
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        if (!chosen.type) return;
        const label = name.value.trim() || chosen.type.label;
        void act(api.tasks.add(page.project, {
            key: taskKey(label, tasks.map(task => task.key)), type: chosen.type.key, name: label,
            classes: parseClasses(classes.value),
        }), `Added the ${label} task.`).then(() => toggle(false));
    });
    const option = (type: AnnotationTypeInfo) => {
        const why = unavailable(type);
        const button = h('button', {
            type: 'button', class: 'vf-task-picker__type', disabled: why !== null, 'data-type': type.key,
            onclick: () => {
                chosen.type = type;
                box.querySelectorAll('.vf-task-picker__type').forEach(b => b.classList.toggle('is-on', b === button));
                name.value = type.label;
                form.hidden = false;
                add.disabled = false;
                name.focus();
            },
        }, h('i', { class: annotationTypeUI(type.key).icon, 'aria-hidden': 'true' }), type.label,
        why ? h('span', { class: 'vf-task-picker__why' }, why) : null);
        return button;
    };
    const group = (title: string, list: AnnotationTypeInfo[]) => list.length ? [
        h('p', { class: 'vf-task-picker__group' }, title),
        h('div', { class: 'vf-task-picker__types' }, ...list.map(option)),
    ] : [];
    const open = types.filter(type => unavailable(type) === null);
    const closed = types.filter(type => unavailable(type) !== null);
    box.replaceChildren(
        h('h3', {}, 'Add a task: pick a type'),
        h('p', { class: 'vf-muted' }, 'From the annotation-type registry: types from plugins appear here too.'),
        ...group('Objects on the image', open.filter(type => type.scope === 'object')),
        ...group('One per image', open.filter(type => type.scope === 'item')),
        ...group('Not in this project', closed),
        form,
    );
}

function toggle(show: boolean): void {
    const button = requireId('task-add');
    button.setAttribute('aria-expanded', String(show));
    const box = requireId('task-picker');
    box.hidden = !show;
    if (show) picker();
}

/** Re-read the tasks after a schema save or a class change made elsewhere. */
export async function reloadTaskSettings(): Promise<void> {
    if (!page) return;
    try {
        await reload();
    } catch (error) {
        flash(feedback(), errorText(error), 'error');
    }
}

export async function initTaskSettings(settings: TaskSettings): Promise<void> {
    page = settings;
    const add = requireId<HTMLButtonElement>('task-add');
    add.disabled = !page.writer;
    add.addEventListener('click', () => toggle(requireId('task-picker').hidden));
    try {
        types = await api.annotationTypes();
        await reload();
    } catch (error) {
        flash(feedback(), errorText(error), 'error');
    }
}
