/** The task being worked on: its type's tools, and its classes. */
import { rememberTasks } from '../../core/api.js';
import { annotationTypeUI, type AnnotationTypeUI } from '../../core/annotypes/registry.js';
import { classColour, setCurrentStyleConfig } from '../../core/annotypes/styles.js';
import type { Annotation, ClassSchema, ProjectTask } from '../../core/types.js';
import { config, tasks } from './page.js';
import { requestDraw } from './redraw.js';
import { pickClass } from './selection.js';
import { takeTool } from './tool.js';

/** How the tasks not being worked on show: not at all, faded, or as they are (and pickable). */
export type OtherTasks = 'hidden' | 'dimmed' | 'full';

/** What a line of text is labelled as when no class is picked. */
export const TEXT_LABEL = 'text';

interface TaskInHand {
    task: ProjectTask;
    /** The task's type: its tools and what it stores. */
    type: AnnotationTypeUI;
    /** Each class's colour, in the project's class order: the project layout's, or the default palette's. */
    colours: Record<string, string>;
    others: OtherTasks;
}

const about = (task: ProjectTask): Omit<TaskInHand, 'others'> => ({
    task,
    type: annotationTypeUI(task.type),
    colours: Object.fromEntries(task.classes.map((name) => [name, classColour(name)])),
});

rememberTasks(tasks);
// Every task's classes, so a label keeps its colour whichever task is in view.
setCurrentStyleConfig(config.annotationStyleConfig, tasks.flatMap((task) => task.classes));

const state: TaskInHand = { ...about(tasks[0]), others: 'dimmed' };

export const work: Readonly<TaskInHand> = state;

/**
 * Work on another task: its first class and its first tool are in hand.
 * The image's class and the selection are the new task's to pick.
 */
export function takeTask(task: ProjectTask): void {
    Object.assign(state, about(task));
    pickClass(task.classes[0] ?? null);
    takeTool(state.type.tools[0]);
}

takeTask(tasks[0]);

export function showOtherTasks(how: OtherTasks): void {
    state.others = how;
    requestDraw();
}

/** Whether an annotation answers the task being worked on (or the project has only the one). */
export function ownTask(annotation: Annotation): boolean {
    return !annotation.task || annotation.task === work.task.key;
}

/** The type of the task an annotation answers. */
export function typeOf(annotation: Annotation): AnnotationTypeUI {
    if (ownTask(annotation)) return work.type;
    return annotationTypeUI(tasks.find((task) => task.key === annotation.task)?.type ?? '');
}

/** File a new annotation under the task being worked on. */
export function claim<T extends Annotation>(annotation: T): T {
    annotation.task ??= work.task.key;
    return annotation;
}

/** The class schema (attributes and skeleton) of an annotation's task and class. */
export function schemaFor(annotation: Annotation): ClassSchema | undefined {
    const task = ownTask(annotation) ? work.task : tasks.find((candidate) => candidate.key === annotation.task);
    return task?.class_schemas?.[annotation.label];
}
