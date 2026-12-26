/** The tasks of a Multi-task project, each with its type, its name and its classes. */
import { taskKey } from '../../core/annotypes/registry.js';
import { api } from '../../core/api.js';
import { flashRetry, h, queryAll, requireId, requireQuery } from '../../core/dom.js';
import type { AnnotationTypeInfo, TaskCreate } from '../../core/types.js';
import { enhanceSelect } from '../../ui/select.js';
import { parseClasses } from '../classPicker.js';

const host = requireId('task-rows');
const rows = (): HTMLElement[] => queryAll('.np-task', host);
/** The annotation types that tasks on the same image can have, once asked for. */
let mixable: AnnotationTypeInfo[] = [];
let changed = (): void => undefined;

/** One task of a Multi-task project: its type, its name and its classes. */
function taskRow(type: string, name: string): HTMLElement {
    const select = h('select', { class: 'vf-select', 'aria-label': 'Annotation type', 'data-task-type': '' },
        ...mixable.map((t) => h('option', { value: t.key }, t.label)));
    select.value = type;
    const row = h('div', { class: 'np-task' },
        select,
        h('input', { type: 'text', class: 'vf-input', 'aria-label': 'Task name', 'data-task-name': '',
                     value: name, placeholder: 'Objects' }),
        h('input', { type: 'text', class: 'vf-input', 'aria-label': 'Classes', 'data-task-classes': '',
                     placeholder: 'car, truck, person', autocomplete: 'off' }),
        h('button', { type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', 'aria-label': `Remove ${name || 'task'}`,
                      'data-tip': `Remove ${name || 'task'}`, 'data-tip-side': 'left',
                      onclick: () => { row.remove(); changed(); } },
          h('i', { class: 'fas fa-xmark', 'aria-hidden': 'true' })));
    enhanceSelect(select);
    return row;
}

/** Add tasks, once their types are known; to `start`, only where there is none yet. */
async function add(tasks: ReadonlyArray<readonly [type: string, name: string]>, start = false): Promise<void> {
    try {
        if (!mixable.length) mixable = (await api.annotationTypes()).filter((type) => type.shares.includes('image'));
    } catch (error) {
        flashRetry(host, 'Could not load the annotation types', error, () => void add(tasks, start));
        return;
    }
    if (!rows().length) host.replaceChildren();
    else if (start) return;
    host.append(...tasks.map(([type, name]) => taskRow(type, name)));
    changed();
}

/** Two tasks to start from: objects and the image's class. */
export const startTasks = (): Promise<void> => add([['box', 'Objects'], ['classification', 'Weather']], true);

/** `onChange`: a task came or went. */
export function initTaskRows(onChange: () => void): void {
    changed = onChange;
    requireId('add-task').addEventListener('click', () => void add([['box', '']]));
}

/** The tasks as the form has them, each with a key no earlier one took. */
export function tasksOf(): TaskCreate[] {
    const tasks: TaskCreate[] = [];
    for (const row of rows()) {
        const name = requireQuery<HTMLInputElement>('[data-task-name]', row).value.trim();
        tasks.push({
            key: taskKey(name, tasks.map((task) => task.key)),
            type: requireQuery<HTMLSelectElement>('[data-task-type]', row).value,
            name,
            classes: parseClasses(requireQuery<HTMLInputElement>('[data-task-classes]', row).value),
        });
    }
    return tasks;
}

/** Why the tasks cannot be created as they are, or null. */
export function taskBlocker(): string | null {
    const tasks = tasksOf();
    if (!tasks.length) return 'Add a task.';
    if (tasks.some((task) => !task.name)) return 'Name every task.';
    if (tasks.some((task) => !task.classes?.length)) return 'Give every task at least one class.';
    return null;
}
