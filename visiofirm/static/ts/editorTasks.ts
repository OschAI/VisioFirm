/**
 * Working on one of a project's tasks at a time.
 *
 * The task switcher above the canvas picks the active task (Alt+1-9, or a
 * click on another task's object when other tasks show in full); the tool
 * rail, the class bar and the shortcuts follow it. Other tasks' objects stay
 * hidden, faded or shown as they are. A project of one task -- every preset --
 * shows no switcher and works as it always has.
 */

import { annotationTypeUI } from './annotypes/registry.js';
import { h, queryAll } from './dom.js';
import {
    activeTask,
    activeType,
    annotations,
    otherTasks,
    ownTask,
    readOnly,
    isAnnotationVisible,
    mode,
    setActiveTask,
    setMode,
    setOtherTasks,
    setSelectedAnnotation,
    setSelectedLabel,
    tasks,
    type OtherTasks,
} from './globals.js';
import type { Annotation, ProjectTask } from './types.js';
import { keyCaps } from './ui/keyCaps.js';

/** What the rest of the editor redoes when the active task changes. */
export interface TaskSwitchHooks {
    /** Class bar, tools and shortcuts for the new task. */
    refresh(): void;
    redraw(): void;
}

let hooks: TaskSwitchHooks | null = null;
/** What the switcher last showed, so a redraw that changed nothing touches no DOM. */
let shown = '';

/** The label an image carries in the active task, when that task is one label per image. */
export function itemLabel(): string | null {
    if (!activeType.perItem) return null;
    return annotations.find(a => ownTask(a) && !a.isPreannotation)?.label
        ?? annotations.find(ownTask)?.label ?? null;
}

/**
 * The image's annotations are in: show the active task's selection.
 * Its label for a one-label-per-image task; else its first visible object,
 * unless a 3D scene, a label map or a read-only pass has none to show.
 */
export function selectForTask({ scene }: { scene: boolean }): void {
    setSelectedLabel(itemLabel());
    const none = activeType.perItem || activeType.paints || scene || readOnly;
    setSelectedAnnotation(none ? null : annotations.find(a => ownTask(a) && isAnnotationVisible(a)) ?? null);
}

/** Work on ``task``: the switcher, tools, classes and selection follow. */
export function switchTask(task: ProjectTask, { keepSelection = false } = {}): void {
    if (task.key === activeTask?.key) return;
    const tool = mode;
    setActiveTask(task);
    if (keepSelection) {
        // Picked with the select tool, which every task with objects has: keep it in hand.
        setMode(tool);
        setSelectedLabel(itemLabel());
    } else {
        selectForTask({ scene: false });
    }
    hooks?.refresh();
    refreshTaskSwitcher();
    hooks?.redraw();
}

/** A click picked another task's object (shown in full): carry on in its task. */
export function followSelection(anno: Annotation): void {
    if (ownTask(anno)) return;
    const task = tasks.find(t => t.key === anno.task);
    if (task) switchTask(task, { keepSelection: true });
}

/** Each task's chip text, in one pass over the annotations: its object count, or an image class. */
function counts(): Map<string, string> {
    const number = new Map<string, number>();
    const first = new Map<string, string>();
    for (const a of annotations) {
        if (a.isPreannotation || !a.task) continue;
        number.set(a.task, (number.get(a.task) ?? 0) + 1);
        if (!first.has(a.task)) first.set(a.task, a.label);
    }
    return new Map(tasks.map(t => [
        t.key,
        annotationTypeUI(t.type).perItem ? first.get(t.key) ?? '' : String(number.get(t.key) ?? 0),
    ]));
}

/** Redraw the chips' counts and the active one; called on every redraw, so cheap when nothing changed. */
export function refreshTaskSwitcher(): void {
    const strip = document.getElementById('task-strip');
    if (!strip || strip.hidden) return;
    const text = counts();
    const state = `${activeTask?.key}|${otherTasks}|${[...text.values()].join('|')}`;
    if (state === shown) return;
    shown = state;
    for (const chip of queryAll<HTMLButtonElement>('.task-chip', strip)) {
        const active = chip.dataset.task === activeTask?.key;
        chip.classList.toggle('is-active', active);
        chip.setAttribute('aria-selected', String(active));
        chip.querySelector('.task-chip__count').textContent = text.get(chip.dataset.task ?? '') ?? '';
    }
    for (const button of queryAll<HTMLButtonElement>('[data-other-tasks]', strip)) {
        button.classList.toggle('active', button.dataset.otherTasks === otherTasks);
        button.setAttribute('aria-pressed', String(button.dataset.otherTasks === otherTasks));
    }
}

function chip(task: ProjectTask, index: number): HTMLButtonElement {
    const type = annotationTypeUI(task.type);
    return h('button', {
        type: 'button', class: 'task-chip', role: 'tab', 'data-task': task.key,
        'aria-selected': 'false',
        onclick: () => switchTask(task),
    },
    h('i', { class: type.icon, 'aria-hidden': 'true' }),
    h('span', { class: 'task-chip__name' }, task.name),
    h('span', { class: `task-chip__count${type.perItem ? ' task-chip__count--value' : ''}` }),
    index < 9 ? keyCaps(`alt+${index + 1}`, { hidden: true }) : null);
}

const OTHER_TASKS: Array<[OtherTasks, string]> = [['hidden', 'Hidden'], ['dimmed', 'Dimmed'], ['full', 'Full']];

/** The switcher, on a project of several tasks; Alt+1-9 switch too (imageActions.ts). */
export function initTaskSwitcher(taskHooks: TaskSwitchHooks): void {
    hooks = taskHooks;
    const strip = document.getElementById('task-strip');
    if (!strip || tasks.length < 2) return;
    const others = h('div', { class: 'view-switch task-strip__others', role: 'group', 'aria-label': 'Other tasks' },
        ...OTHER_TASKS.map(([value, label]) => h('button', {
            type: 'button', class: 'view-switch-btn', 'data-other-tasks': value,
            onclick: () => {
                setOtherTasks(value);
                refreshTaskSwitcher();
                hooks?.redraw();
            },
        }, label)));
    strip.replaceChildren(
        h('div', { class: 'task-strip__tasks', role: 'tablist', 'aria-label': 'Tasks' }, ...tasks.map(chip)),
        h('span', { class: 'task-strip__spacer' }),
        h('span', { class: 'task-strip__label' }, 'Other tasks'),
        others,
    );
    strip.hidden = false;
    refreshTaskSwitcher();
}
