/** The classes card: the classes of one task, added, renamed, merged, ordered and deleted. */
import { call } from '../../core/api.js';
import { errorText, flash, h, plural, requireId, requireQuery } from '../../core/dom.js';
import type { AskedChange, ClassLock, ClassSchema, ProjectTask } from '../../core/types.js';
import { askForChanges, offerToAsk } from '../../ui/askForChange.js';
import { whileBusy } from '../../ui/busy.js';
import { vfConfirm } from '../../ui/dialog.js';
import { renameInHand } from '../schema/state.js';
import { redrawList, savedNote, watchUnsaved } from './cards.js';
import { openClassSchemaEditor } from './classAttributes.js';
import { renderLayout } from './layout.js';
import {
    base, colourOf, opened, settings, shownClasses, shownTask, showTask, takeClasses, takeClassSchema, takeStyle, type ProjectSettings,
} from './state.js';
import { reloadTaskSettings } from './taskList.js';

const feedback = (): HTMLElement => requireId('classes-feedback');
const failed = (error: unknown): void => flash(feedback(), errorText(error), 'error');
/** An edit was refused. Because the list was locked since the page opened: offer to ask for it. */
async function refused(error: unknown): Promise<void> {
    if (await offerToAsk(opened.project, error)) renderClasses();
    else failed(error);
}

/** Set when the class list is not this person's to change: the card says why, and each edit is asked for if it can be. */
const lock = opened.class_lock;
const addLock = opened.class_add_lock;
const isFixed = (held: ClassLock | null): boolean => held !== null && !held.can_ask;
const fixed = isFixed(lock);

/** Edits run one after another: each starts from the classes that the one before left. */
let last: Promise<unknown> = Promise.resolve();
function inTurn<T>(act: () => Promise<T>): Promise<T> {
    const turn = last.then(act);
    last = turn.catch((): undefined => undefined);
    return turn;
}

/** What to ask of the server, for the task the card showed when it was asked. */
interface Edit {
    method: 'POST' | 'PUT';
    /** After the address of the project's classes. A class is named in the body: no address holds every name. */
    path: string;
    body?(classes: string[]): unknown;
    done: string;
    /** The same as a request, for a locked list. */
    asks(classes: string[]): AskedChange;
    /** The name a class has from now on, by the one it had. */
    renamed?: Record<string, string>;
}

const pathOf = (path: string, task: string | undefined): string =>
    `${base}/classes${path}${task ? `?${new URLSearchParams({ task }).toString()}` : ''}`;

/** Run an edit, then redraw the lists from the server's answer; false when it failed, which the card says. Of a locked list, ask for it. */
function change(edit: Edit): Promise<boolean> {
    const task = shownTask()?.key;
    return inTurn(async () => {
        const now = settings.tasks.find(({ key }) => key === task)?.classes ?? settings.classes;
        const asked = edit.asks(now);
        const held = asked.action === 'add' ? addLock : lock;
        if (held) {
            const sent = await askForChanges(opened.project, held, [{ ...asked, task }]);
            renderClasses();  // a name typed goes back to what it is
            return sent;
        }
        try {
            const result = await call<{ classes: string[] } | string[]>(edit.method, pathOf(edit.path, task), edit.body?.(now));
            for (const [from, to] of Object.entries(edit.renamed ?? {})) renameInHand(task, from, to);
            takeClasses(task, Array.isArray(result) ? result : result.classes);
            const fresh = await call<ProjectSettings>('GET', `${base}/settings`);
            takeStyle(fresh.annotation_style, undefined, edit.renamed);
            renderClasses();
            renderLayout();
            // And in the builder: it saves the whole schema, and with the old classes in hand would take this back.
            void reloadTaskSettings();
            flash(feedback(), edit.done, 'ok');
            return true;
        } catch (error) {
            await refused(error);
            return false;
        }
    });
}

function moveClass(name: string, by: number): Promise<boolean> {
    const moved = (classes: string[]): string[] => {
        const order = classes.filter((other) => other !== name);
        order.splice(Math.max(0, classes.indexOf(name) + by), 0, name);
        return order;
    };
    return change({
        method: 'PUT', path: '', done: 'Order saved.',
        body: (classes) => ({ classes: moved(classes) }), asks: (classes) => ({ action: 'reorder', classes: moved(classes) }),
    });
}

/** How many annotations and suggestions the class has: what an edit of it would do to them, which it does not do yet. */
async function objectsOf(name: string, path: string, body: Record<string, unknown>): Promise<string> {
    const { changed } = await call<{ changed: number }>('POST', pathOf(path, shownTask()?.key), { ...body, dry_run: true });
    return changed ? `${changed === 1 ? 'The 1 object' : `All ${plural(changed, 'object')}`} of the class “${name}”, suggestions included,` : '';
}

async function askToMerge(from: string, to: string): Promise<boolean> {
    const objects = await objectsOf(from, '/merge', { sources: [from], target: to });
    return vfConfirm({
        title: `Merge the class “${from}” into “${to}”?`,
        body: `“${to}” exists already. ${objects ? `${objects} get the class “${to}”.` : `No object has the class “${from}” yet.`}`,
        confirm: 'Merge',
    });
}

async function renameClass(from: string, typed: string): Promise<void> {
    const to = typed.trim();
    if (!to || to === from) return;
    if (!shownClasses().includes(to)) {
        await change({
            method: 'POST', path: '/rename', body: () => ({ name: from, new_name: to }),
            done: `Renamed to "${to}".`, renamed: { [from]: to }, asks: () => ({ action: 'rename', from, to }),
        });
        return;
    }
    try {
        if (!lock && !await askToMerge(from, to)) {
            renderClasses();
            return;
        }
    } catch (error) {
        renderClasses();
        await refused(error);
        return;
    }
    await change({
        method: 'POST', path: '/merge', body: () => ({ sources: [from], target: to }), done: `Merged "${from}" into "${to}".`,
        asks: () => ({ action: 'merge', sources: [from], target: to }),
    });
}

async function deleteClass(name: string): Promise<void> {
    const edit: Edit = {
        method: 'POST', path: '/delete', body: () => ({ name, delete_annotations: true }), done: `Deleted "${name}".`,
        asks: () => ({ action: 'delete', name, delete_annotations: true }),
    };
    try {
        if (lock) {
            await change(edit);
            return;
        }
        const objects = await objectsOf(name, edit.path, { name, delete_annotations: true });
        const sure = await vfConfirm({
            title: `Delete the class “${name}”?`,
            body: objects ? `${objects} are deleted with it.` : 'No object has it yet.',
            confirm: 'Delete', danger: true,
        });
        if (sure) await change(edit);
    } catch (error) {
        await refused(error);
    }
}

const editAttributes = (task: ProjectTask, name: string): Promise<void> => openClassSchemaEditor({
    project: opened.project,
    taskKey: task.key,
    taskType: task.type,
    media: opened.media,
    className: name,
    classes: task.classes,
    onSaved: (saved: ClassSchema) => {
        takeClassSchema(task.key, saved);
        renderClasses();
        savedNote(feedback());
        // The other cards too: this can be another class by now, if somebody renamed it.
        void reloadTaskSettings();
    },
});

function classRow(name: string, index: number, { length }: string[]): HTMLElement {
    const task = shownTask();
    const input = h('input', { class: 'vf-input vf-class-list__name', value: name, 'aria-label': `Rename ${name}`, disabled: fixed });
    input.addEventListener('change', () => void renameClass(name, input.value));
    input.addEventListener('keydown', (event) => {
        if (event.key !== 'Enter') return;
        // Its press ends here: it must not also answer the question that leaving the field may ask.
        event.preventDefault();
        input.blur();
    });
    const button = (icon: string, label: string, act: () => void, disabled = false) => h('button', {
        type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', 'data-tip': label, 'aria-label': label,
        disabled, onclick: act,
    }, h('i', { class: `fa-solid ${icon}`, 'aria-hidden': 'true' }));
    const swatch = h('span', { class: 'vf-swatch' });
    swatch.style.background = colourOf(name);
    return h('li', { 'data-class': name },
        h('span', { class: 'vf-class-list__index' }, String(index + 1)), swatch, input,
        button('fa-sliders', `Edit attributes and skeleton for ${name}`, () => {
            if (task) void editAttributes(task, name).catch(failed);
        }, !task),
        button('fa-arrow-up', `Move ${name} up`, () => void moveClass(name, -1), fixed || index === 0),
        button('fa-arrow-down', `Move ${name} down`, () => void moveClass(name, 1), fixed || index === length - 1),
        button('fa-trash', `Delete ${name}`, () => void deleteClass(name), fixed));
}

export function renderClasses(): void {
    redrawList(requireId('class-list'), shownClasses().map(classRow));
    // Several tasks: pick whose classes to edit.
    const { tasks } = settings;
    const picker = requireId('class-task');
    const shown = shownTask()?.key;
    picker.hidden = tasks.length < 2;
    picker.replaceChildren(...(tasks.length < 2 ? [] : tasks.map(({ key, name }) => h('button', {
        type: 'button', class: `view-switch-btn${key === shown ? ' active' : ''}`,
        'aria-pressed': String(key === shown),
        onclick: () => {
            showTask(key);
            renderClasses();
        },
    }, name))));
}

export function initClasses(): void {
    const form = requireId<HTMLFormElement>('class-add');
    const field = requireQuery<HTMLInputElement>('input', form);
    const button = requireQuery<HTMLButtonElement>('button', form);
    field.disabled = button.disabled = isFixed(addLock);
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        const typed = field.value;
        const classes = typed.split(',').map((name) => name.trim()).filter(Boolean);
        void whileBusy(button, async () => {
            const added = await change({
                method: 'POST', path: '', body: () => ({ classes }), done: 'Classes added.', asks: () => ({ action: 'add', classes }),
            });
            // Typed meanwhile: that is for the next time.
            if (added && field.value === typed) field.value = '';
        });
    });
    watchUnsaved(() => field.value.trim() !== '');
    renderClasses();
}
