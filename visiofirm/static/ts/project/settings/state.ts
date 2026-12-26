/**
 * What the cards of a project's settings share: the project, its tasks, whose
 * classes are edited, and the annotation layout in hand. Read `settings`; the
 * functions beside it change it.
 */
import { classColour, normalizeStyleConfig, setCurrentStyleConfig, type StyleConfig } from '../../core/annotypes/styles.js';
import { project } from '../../core/api/paths.js';
import { readConfig } from '../../core/dom.js';
import type { ClassLock, ClassSchema, Media, ProjectTask } from '../../core/types.js';

/** The settings as the server has them; see visiofirm/schemas/project_settings.py. */
export interface ProjectSettings {
    project: string;
    name: string;
    media: Media;
    /** The first task's. */
    classes: string[];
    /** Why the person may not change the classes there are, or null. */
    class_lock: ClassLock | null;
    /** The same of adding classes, which takes less of a role. */
    class_add_lock: ClassLock | null;
    annotation_style: unknown;
    org: string;
    org_name: string;
    visibility: 'organisation' | 'private';
    workflow: WorkflowSettings;
}

/** A shared project's team workflow; see visiofirm/schemas/workflow.py. */
export interface WorkflowSettings {
    overlap: number;
    review: 'off' | 'all' | 'sample';
    review_sample: number;
    self_review: boolean;
    skip: 'requeue' | 'others' | 'ignore';
    skip_comment: boolean;
    reject: 'same' | 'others' | 'none';
    task_limit: number | null;
}

/** As it was when the page opened. */
export const opened = readConfig<ProjectSettings>('project-settings');
export const base = project(opened.project);

interface SettingsState {
    /** The project's tasks, without the archived ones; none before they are read. */
    tasks: ProjectTask[];
    /** Whose classes the card shows; none named means the first task's. */
    task: string | null;
    /** The first task's classes, for as long as the tasks are not read. */
    classes: string[];
    /** The layout as the server has it, of every class; the part of it shown here; and that part in hand. */
    layout: unknown;
    savedStyle: StyleConfig;
    style: StyleConfig;
}

const state: SettingsState = {
    tasks: [], task: null, classes: opened.classes, layout: opened.annotation_style,
    savedStyle: normalizeStyleConfig(opened.annotation_style, opened.classes),
    style: normalizeStyleConfig(opened.annotation_style, opened.classes),
};
export const settings: Readonly<SettingsState> = state;

/** The task whose classes the card shows; undefined before the tasks are read. */
export const shownTask = (): ProjectTask | undefined => state.tasks.find(({ key }) => key === state.task) ?? state.tasks[0];

export const shownClasses = (): string[] => shownTask()?.classes ?? state.classes;

/** Every task's classes, for their colours: a label keeps its colour in every task. */
export const allClasses = (): string[] => (state.tasks.length ? [...new Set(state.tasks.flatMap(({ classes }) => classes))] : state.classes);

/** The colour of a class in the layout in hand. */
export function colourOf(name: string): string {
    setCurrentStyleConfig(state.style, allClasses());
    return classColour(name);
}

const same = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b);

export const isLayoutEdited = (): boolean => !same(state.style, state.savedStyle);

/** The server's layout has come, while the one in hand came from `from`: what was edited since stays. */
export function takeStyle(layout: unknown, from: StyleConfig = state.savedStyle, renamed: Readonly<Record<string, string>> = {}): void {
    const fresh = normalizeStyleConfig(layout, allClasses());
    const mine = state.style;
    const style = structuredClone(fresh);
    if (!same(mine.defaults, from.defaults)) style.defaults = mine.defaults;
    if (!same(mine.selected, from.selected)) style.selected = mine.selected;
    if (!same(mine.preannotation, from.preannotation)) style.preannotation = mine.preannotation;
    for (const [name, own] of Object.entries(mine.classes)) {
        const now = renamed[name] ?? name;
        if (now in style.classes && !same(own, from.classes[name])) style.classes[now] = own;
    }
    Object.assign(state, { layout, style, savedStyle: fresh });
}

/** Change the layout in hand. */
export function editStyle(change: (style: StyleConfig) => void): void {
    change(state.style);
}

export function showTask(key: string): void {
    state.task = key;
}

/** The classes of a task are now these; without one, the first task's before the tasks are read. */
export function takeClasses(task: string | undefined, classes: string[]): void {
    if (task === undefined) state.classes = classes;
    state.tasks = state.tasks.map((other) => (other.key === task ? { ...other, classes } : other));
}

/** The attributes and skeleton of a class were saved. */
export function takeClassSchema(task: string, schema: ClassSchema): void {
    state.tasks = state.tasks.map((other) => (other.key === task
        ? { ...other, class_schemas: { ...other.class_schemas, [schema.name]: schema } } : other));
}

/** The tasks were read; false when nothing of them that is shown is new. */
export function takeTasks(tasks: ProjectTask[]): boolean {
    const shown = (list: ProjectTask[]): unknown => list.map(({ key, name, classes }) => [key, name, classes]);
    const news = !same(shown(tasks), shown(state.tasks));
    state.tasks = tasks;
    if (news) takeStyle(state.layout);
    return news;
}
