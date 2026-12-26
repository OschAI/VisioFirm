/**
 * Project settings' dialog for one class's attribute schema and keypoint skeleton.
 *
 * Saving goes through PUT .../classes/{class}/schema, so the server validates every
 * definition and value, and refuses what was read before somebody else's change.
 */
import { api, ApiError } from '../../core/api.js';
import { errorText, h } from '../../core/dom.js';
import { uid } from '../../core/place.js';
import type { ClassSchema, Media } from '../../core/types.js';
import { whileBusy } from '../../ui/busy.js';
import { openDialog } from '../../ui/dialog.js';
import { initSelects } from '../../ui/select.js';
import { notifyError } from '../../ui/tray.js';
import { CHANGED_MEANWHILE } from '../schema/document.js';
import { classRule, same, type ClassParts } from '../schema/merge.js';
import { mergeOrAsk } from '../schema/mergeDialog.js';
import { schemaFields } from './classSchemaFields.js';

export interface ClassSchemaEditorOptions {
    project: string;
    taskKey: string;
    taskType: string;
    media: Media;
    className: string;
    /** The task's classes as the page shows them: one that is not among them came since. */
    classes: readonly string[];
    onSaved: (schema: ClassSchema) => void;
}

const isStatus = (error: unknown, status: number): boolean => error instanceof ApiError && error.status === status;

/** The class's fields, and what the server had when they were filled in; each way to store them says how it went. */
async function openClass(options: ClassSchemaEditorOptions) {
    const { project, taskKey } = options;
    let { className } = options;
    const read = () => api.projects.classSchema(project, className, taskKey);
    let stored = await read();
    let fields = schemaFields(options, stored.schema);

    /** Put what is in the dialog, also what was typed meanwhile, on top of what the server has now; false when that is left. */
    const bringTogether = async (now: typeof stored): Promise<boolean> => {
        // As the dialog reads them, so that only what a person changed differs.
        const shown = (schema: ClassSchema): ClassParts => schemaFields(options, schema).read();
        const both = await mergeOrAsk(classRule, shown(stored.schema), fields.read(), shown(now.schema));
        if (!both) return false;
        const { element } = fields;
        fields = schemaFields(options, both);
        element.replaceWith(fields.element);
        initSelects(fields.element);
        stored = now;
        return true;
    };
    /** Store what is in the dialog; whether it can close: not when there is more to look over, or typed meanwhile. */
    const save = async (): Promise<boolean> => {
        const sent = fields.read();
        try {
            stored = await api.projects.setClassSchema(project, className, sent, taskKey, stored.etag);
        } catch (error) {
            if (!isStatus(error, 412)) throw error;
            const now = await read();
            if (same(stored.schema, now.schema)) {  // something else of the project changed
                stored = now;
                return save();
            }
            throw new Error(await bringTogether(now) ? CHANGED_MEANWHILE : 'Not saved: somebody else changed this class meanwhile. Save again to choose what stays.');
        }
        options.onSaved(stored.schema);
        try {
            return same(fields.read(), sent);
        } catch {
            return false;  // half typed
        }
    };
    return {
        element: fields.element,
        name: () => className,
        save,
        /** The classes this one may be by now, when it is gone. */
        candidates: async (): Promise<string[]> => (await api.tasks.list(project)).find(({ key }) => key === taskKey)
            ?.classes.filter((name) => !options.classes.includes(name)) ?? [],
        /** Go on with what is in the dialog as the schema of another class. */
        moveTo: async (name: string): Promise<boolean> => {
            const now = await api.projects.classSchema(project, name, taskKey);
            if (!await bringTogether(now)) return false;
            className = name;
            return true;
        },
    };
}

/** Open the dialog for one class, with its schema as the server has it now. */
export async function openClassSchemaEditor(options: ClassSchemaEditorOptions): Promise<void> {
    const edited = await openClass(options);
    if (document.querySelector('.vf-schema-dialog')) return;  // pressed twice
    const problem = h('div', { class: 'vf-flash vf-flash-error', role: 'alert', hidden: true });
    const say = (text: string, ...more: HTMLElement[]): void => {
        problem.replaceChildren(text, ...more);
        problem.hidden = false;
    };
    const titleId = uid('vf-schema-title');
    const title = h('h2', { id: titleId });
    const showName = (): void => { title.textContent = `Attributes and skeleton · ${edited.name()}`; };
    showName();
    const save = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary' }, 'Save');
    const form = h('form', { class: 'vf-modal-form' },
        h('div', { class: 'vf-dialog__head' }, h('div', {}, title, h('p', {}, 'What the editor asks for each object of this class.'))),
        edited.element,
        problem,
        h('div', { class: 'vf-modal-actions' },
            h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close() }, 'Cancel'), save));
    const dialog = h('dialog', { class: 'vf-dialog vf-schema-dialog', 'aria-labelledby': titleId }, form);
    dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(); });

    /** Say that the class is gone, and offer those that it may be now. */
    const sayGone = async (): Promise<void> => {
        const names = await edited.candidates();
        say(`Somebody renamed or deleted “${edited.name()}” meanwhile. What you typed is still here, to copy${names.length ? ' or to save for:' : '.'} `,
            ...names.map((name) => h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm',
                onclick: () => void edited.moveTo(name).then((moved) => {
                    if (!moved) return;
                    showName();
                    form.requestSubmit(save);
                }, (error: unknown) => say(errorText(error))),
            }, name)));
    };
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        problem.hidden = true;
        void whileBusy(save, async () => {
            try {
                if (await edited.save()) dialog.close();
                else if (dialog.open) say('Saved. What you typed since is not saved yet.');
            } catch (error) {
                // Left meanwhile, it is told where it can still be seen.
                if (!dialog.open) notifyError(`Could not save the attributes of ${edited.name()}`, error);
                say(errorText(error));
                if (isStatus(error, 404)) await sayGone().catch((failed: unknown) => say(errorText(failed)));
            }
        });
    });
    initSelects(form);
    void openDialog(dialog, form.querySelector<HTMLElement>('input, button') ?? save);
}
