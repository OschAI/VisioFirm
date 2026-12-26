/**
 * Working on one of a project's tasks at a time.
 *
 * The task switcher above the canvas picks the active task (Alt+1-9, or a
 * click on another task's object when other tasks show in full); the tool
 * rail, the class bar and the shortcuts follow it. Other tasks' objects stay
 * hidden, faded or shown as they are. A project of one task -- every preset --
 * shows no switcher and works as it always has.
 */

import { annotationTypeUI } from '../core/annotypes/registry.js';
import { h, queryAll, requireQuery, setPicked } from '../core/dom.js';
import { inView } from './state/image.js';
import { tasks } from './state/page.js';
import { select, setImageClass } from './state/selection.js';
import { type OtherTasks, ownTask, showOtherTasks, takeTask, work } from './state/task.js';
import { inHand, takeTool } from './state/tool.js';
import type { Annotation, ProjectTask } from '../core/types.js';
import { keyCaps } from '../ui/keyboard/keyCaps.js';

/** What the rest of the editor redoes when the active task changes. */
export interface TaskSwitchHooks {
    /** Let go of what is being drawn, while the task it is of is still in hand. */
    leave(): void;
    /** Class bar, tools and shortcuts for the new task. */
    refresh(): void;
}

let hooks: TaskSwitchHooks | null = null;
/** What the switcher last showed, so an edit that changed nothing of it touches no DOM. */
let shown = '';

/** The label an image carries in the active task, when that task is one label per image. */
export function itemLabel(): string | null {
    if (!work.type.perItem) return null;
    return inView.annotations.find(a => ownTask(a) && !a.isPreannotation)?.label
        ?? inView.annotations.find(ownTask)?.label ?? null;
}

/**
 * The image's annotations are in: show its label for a one-label-per-image
 * task, and no object selected. A click on a class renames the selected
 * object, so only the person selects one, or attribute mode.
 */
export function selectForTask(): void {
    setImageClass(itemLabel());
    select(null);
}

/** Work on ``task``: the switcher, tools, classes and selection follow. */
export function switchTask(task: ProjectTask, { keepSelection = false } = {}): void {
    if (task.key === work.task.key) return;
    hooks?.leave();
    const tool = inHand.tool;
    takeTask(task);
    if (keepSelection) {
        // Picked with the select tool, which every task with objects has: keep it in hand.
        takeTool(tool);
        setImageClass(itemLabel());
    } else {
        selectForTask();
    }
    hooks?.refresh();
    refreshTaskSwitcher();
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
    for (const a of inView.annotations) {
        if (a.isPreannotation || !a.task) continue;
        number.set(a.task, (number.get(a.task) ?? 0) + 1);
        if (!first.has(a.task)) first.set(a.task, a.label);
    }
    return new Map(tasks.map(t => [
        t.key,
        annotationTypeUI(t.type).perItem ? first.get(t.key) ?? '' : String(number.get(t.key) ?? 0),
    ]));
}

/** Bring the chips' counts and the active one up to date: with every edit too, a drag's every move included. */
export function refreshTaskSwitcher(): void {
    const strip = document.getElementById('task-strip');
    if (!strip || strip.hidden) return;
    const text = counts();
    const state = `${work.task.key}|${work.others}|${[...text.values()].join('|')}`;
    if (state === shown) return;
    shown = state;
    for (const chip of queryAll<HTMLButtonElement>('.task-chip', strip)) {
        const active = chip.dataset.task === work.task.key;
        chip.classList.toggle('is-active', active);
        chip.setAttribute('aria-selected', String(active));
        requireQuery('.task-chip__count', chip).textContent = text.get(chip.dataset.task ?? '') ?? '';
    }
    for (const button of queryAll<HTMLButtonElement>('[data-other-tasks]', strip)) {
        setPicked(button, button.dataset.otherTasks === work.others, 'active');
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

/** The switcher, on a project of several tasks; Alt+1-9 switch too (actions.ts). */
export function initTaskSwitcher(taskHooks: TaskSwitchHooks): void {
    hooks = taskHooks;
    const strip = document.getElementById('task-strip');
    if (!strip || tasks.length < 2) return;
    const others = h('div', { class: 'view-switch task-strip__others', role: 'group', 'aria-label': 'Other tasks' },
        ...OTHER_TASKS.map(([value, label]) => h('button', {
            type: 'button', class: 'view-switch-btn', 'data-other-tasks': value,
            onclick: () => {
                showOtherTasks(value);
                refreshTaskSwitcher();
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
