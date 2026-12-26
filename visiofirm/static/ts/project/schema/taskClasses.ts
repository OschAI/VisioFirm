/** The classes of each task in the builder, with their attributes, keys and skeletons. */
import { api } from '../../core/api.js';
import { annotationTypeUI, isTimeline } from '../../core/annotypes/registry.js';
import { ClassKeys } from '../../core/classKeys.js';
import { h } from '../../core/dom.js';
import { keyLabel } from '../../core/keys.js';
import type { AttributeDef, ClassDoc, TaskDoc } from '../../core/types.js';
import { vfPrompt } from '../../ui/dialog.js';
import { attributeLabel } from '../../ui/fields/index.js';
import { keyCaps } from '../../ui/keyboard/keyCaps.js';
import { recordKey } from '../../ui/keyboard/keyRecorder.js';
import { clone, readSkeleton, schemasOf } from './document.js';
import { openFieldDialog } from './fieldDialog.js';
import { labelled, openForm } from './formDialog.js';
import { fieldLine, iconButton, weightInput, wordButton } from './outlineParts.js';
import { changeAndSave, documentToSave } from './saving.js';
import { schema } from './state.js';
import { change, tell } from './status.js';

const nameOf = (task: TaskDoc): string => task.name ?? task.key;

/** Change a task of the document in hand, found by its key: another card may have changed the document while a dialog was open. */
function changeTask(key: string, how: (task: TaskDoc) => void): void {
    const task = schema.working.tasks.find((other) => other.key === key);
    if (task) change(() => how(task));
    else tell(`The task ${key} is gone meanwhile, so nothing was changed.`, 'error');
}

function changeClass(task: TaskDoc, name: string, how: (cls: ClassDoc) => void, apply = change): void {
    const cls = schema.working.tasks.find(({ key }) => key === task.key)?.classes.find((other) => other.name === name);
    if (cls) apply(() => how(cls));
    else tell(`The class ${name} is gone meanwhile, so nothing was changed.`, 'error');
}

const ask = (title: string, cls: ClassDoc, defn: AttributeDef): Promise<AttributeDef | undefined> => openFieldDialog({
    title, defn, mode: 'attribute', video: schema.options.media === 'video',
    siblings: cls.attributes.filter(({ key }) => key !== defn.key), tasks: schema.working.tasks,
});

async function addAttribute(task: TaskDoc, cls: ClassDoc): Promise<void> {
    const added = await ask(`Add an attribute to ${cls.name}`, cls, { key: '', type: 'select', options: [] });
    if (added) changeClass(task, cls.name, ({ attributes }) => attributes.push(added), changeAndSave);
}

async function editAttribute(task: TaskDoc, cls: ClassDoc, defn: AttributeDef): Promise<void> {
    const updated = await ask(`Edit attribute · ${attributeLabel(defn.key)}`, cls, defn);
    if (!updated) return;
    changeClass(task, cls.name, (now) => {
        const at = now.attributes.findIndex(({ key }) => key === defn.key);
        now.attributes.splice(at < 0 ? now.attributes.length : at, 1, updated);
    }, changeAndSave);
}

async function addClass(task: TaskDoc): Promise<void> {
    const name = await vfPrompt({
        title: `Add a class to ${nameOf(task)}`,
        label: 'Class name',
        validate: (value) => {
            if (!value) return 'Name the class';
            return task.classes.some((cls) => cls.name === value) ? 'This task already has that class' : null;
        },
    });
    if (name) changeTask(task.key, ({ classes }) => classes.push({ name, attributes: [], skeleton: null }));
}

async function editSkeleton(task: TaskDoc, cls: ClassDoc): Promise<void> {
    const text = h('textarea', { class: 'vf-input vf-mono', rows: '10', 'aria-label': 'Skeleton JSON', spellcheck: 'false' },
        cls.skeleton ? JSON.stringify(cls.skeleton, null, 2) : '');
    const skeleton = await openForm({
        title: `Keypoint skeleton · ${cls.name}`,
        intro: `Task ${nameOf(task)}. Joints in order, edges between indices and L/R flip pairs.`,
        content: labelled('Skeleton JSON', text, 'Leave empty for no skeleton template.'),
        submit: 'Save skeleton',
        focus: text,
        read: () => (text.value.trim() ? readSkeleton(text.value) : null),
    });
    if (skeleton === undefined) return;
    changeClass(task, cls.name, (now) => {
        if (skeleton) now.skeleton = skeleton;
        else delete now.skeleton;
    });
}

/** Record a class's key; the server checks it against the other classes, the fields and the editor's actions. */
async function editKey(task: TaskDoc, cls: ClassDoc): Promise<void> {
    let recorded: string | null = null;
    const done = await recordKey({
        title: `Key of ${cls.name}`,
        body: 'A letter or a digit from 1 to 9, alone or with Shift. Every annotator of the project gets it.',
        current: cls.hotkey ?? null,
        save: async (combo) => {
            const tried = clone(schema.working);
            const own = tried.tasks.find(({ key }) => key === task.key)?.classes.find(({ name }) => name === cls.name);
            if (!own) throw new Error(`The class ${cls.name} is gone meanwhile`);
            own.hotkey = combo;
            await api.schema.update(schema.options.project, { document: documentToSave(tried), dry_run: true });
            recorded = combo;
        },
    });
    if (done) changeClass(task, cls.name, (now) => { now.hotkey = recorded; });
}

function keyButton(task: TaskDoc, cls: ClassDoc, shown: string | undefined): HTMLButtonElement {
    return h('button', {
        type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost vf-outline-class-key', 'data-class-key': `${task.key}/${cls.name}`,
        'aria-label': `Change the key of ${cls.name}${shown ? `, now ${keyLabel(shown)}` : ''}`,
        'data-tip': cls.hotkey ? 'Its own key in the editor' : shown ? 'Its place in the list; press to give it a key of its own'
            : 'Give it a key in the editor',
        onclick: () => void editKey(task, cls),
    }, ...shown ? [keyCaps(shown, { className: cls.hotkey ? '' : 'is-default' })]
        : [h('i', { class: 'fas fa-keyboard', 'aria-hidden': 'true' }), 'Key']);
}

function classBlock(task: TaskDoc, cls: ClassDoc, key: HTMLButtonElement | null): HTMLElement {
    const { name, skeleton } = cls;
    const posed = task.type === 'keypoints';
    const pose = skeleton ? `Skeleton ${skeleton.name} · ${skeleton.points.length} joints` : posed ? 'No skeleton template' : null;
    const attributes = cls.attributes.map((defn) => h('div', { class: 'vf-outline-attr', 'data-attr': defn.key },
        ...fieldLine(defn, false),
        iconButton('fa-pen', `Edit attribute ${defn.key} of ${name}`, 'Edit attribute', () => void editAttribute(task, cls, defn)),
        iconButton('fa-trash', `Remove attribute ${defn.key} of ${name}`, 'Remove attribute', () => changeClass(task, name, (now) => {
            now.attributes = now.attributes.filter((other) => other.key !== defn.key);
        }))));
    return h('div', { class: 'vf-outline-class', 'data-class': name },
        h('div', { class: 'vf-outline-class-head' },
            h('strong', {}, name),
            pose ? h('span', { class: 'vf-outline-summary' }, pose) : null,
            h('span', { class: 'vf-outline-spacer' }),
            key,
            posed ? wordButton('fa-bone', 'Skeleton', `Edit skeleton for ${name}`, () => void editSkeleton(task, cls)) : null,
            wordButton('fa-plus', 'Attribute', `Add attribute to ${name}`, () => void addAttribute(task, cls)),
            iconButton('fa-trash', `Remove class ${name} from ${nameOf(task)}`, 'Remove class', () => changeTask(task.key, (now) => {
                now.classes = now.classes.filter((other) => other.name !== name);
            }))),
        attributes.length ? h('div', { class: 'vf-outline-attrs' }, ...attributes) : h('span', { class: 'vf-muted ' }, 'No attributes'));
}

/** Whether the editor lists the classes of a task: a video's lists those of one task only, so the others' have no key to press. */
function isListed(task: TaskDoc): boolean {
    if (schema.options.media !== 'video') return true;
    const active = schema.working.tasks.filter(({ archived }) => !archived);
    return task === (active.find(({ type }) => !isTimeline(type)) ?? active[0]);
}

function taskBlock(task: TaskDoc): HTMLElement {
    const type = annotationTypeUI(task.type);
    const keys = new ClassKeys(task.classes.map(({ name }) => name), schemasOf(task));
    const listed = isListed(task);
    return h('div', { class: 'vf-outline-task', 'data-task': task.key },
        h('div', { class: 'vf-outline-task-head' },
            h('i', { class: type.icon, 'aria-hidden': 'true' }),
            h('strong', {}, nameOf(task)),
            h('code', { class: 'vf-outline-key' }, task.key),
            h('span', { class: 'vf-outline-pill' }, isTimeline(task.type) ? 'Timeline' : type.perItem ? 'Item' : 'Object'),
            h('span', { class: 'vf-outline-spacer' }),
            weightInput(nameOf(task), task.agreement_weight, (weight) => changeTask(task.key, (now) => {
                if (weight === undefined) delete now.agreement_weight;
                else now.agreement_weight = weight;
            })),
            wordButton('fa-plus', 'Class', `Add class to ${nameOf(task)}`, () => void addClass(task), 'vf-btn vf-btn--sm')),
        ...task.classes.map((cls) => classBlock(task, cls, listed ? keyButton(task, cls, keys.keyFor(cls.name)) : null)));
}

/** The section of the tasks' classes, of the document in hand. */
export const taskClassesSection = (): HTMLElement => h('section', { class: 'vf-outline-section' },
    h('div', { class: 'vf-outline-head' },
        h('h4', {}, 'Classes, attributes and skeletons'),
        h('span', { class: 'vf-hint' }, 'Per task, from the annotation types.')),
    ...schema.working.tasks.map(taskBlock));
