/** The sidebar's editor of the event or segment picked on the timeline. */
import { h, requireId } from '../../core/dom.js';
import { isJson } from '../../core/json.js';
import type { AttributeDef, TimestampedEvent } from '../../core/types.js';
import { renderAttributeForm, type AttributeForm } from '../../ui/fields/index.js';
import { enhanceSelect } from '../../ui/select.js';
import { enhanceStepper } from '../../ui/stepper.js';
import { frameNumber, lastIndex } from '../state/clip.js';
import { deleteSelectedItem } from './marking.js';
import {
    canMark, classAttributes, defaultValues, itemStore, itemsOf, pickItem, pickedItem, putItems, taskByKey, type ItemKind,
} from './store.js';

const host = requireId('timeline-item-panel');
/** The attributes of the one shown, and where what is wrong with it is said. */
let shown: { form: AttributeForm | null; issues: HTMLElement } | null = null;

/** Change the picked one: the one in the list now, which a save replaces by the server's copy. */
function change(edit: (item: TimestampedEvent) => void, origin?: string): void {
    const picked = pickedItem();
    if (!picked || !canMark()) return;
    edit(picked.item);
    putItems(picked.kind, itemsOf(picked.kind), origin);
}

function labelField({ task, label }: TimestampedEvent, disabled: boolean): HTMLSelectElement {
    const names = taskByKey(task)?.classes.map(({ name }) => name) ?? [label];
    const select = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': 'Class', disabled },
        ...names.map((name) => new Option(name, name, false, name === label)));
    select.addEventListener('change', () => change((item) => {
        item.label = select.value;
        item.values = defaultValues(item.task, item.label);
    }));
    return select;
}

/** A field for a frame number; `set` keeps one within the video and says which it became. */
function frameField(name: string, value: number, limits: { min: number; max: number }, disabled: boolean,
                    set: (item: TimestampedEvent, value: number) => number): HTMLInputElement {
    const input = h('input', {
        type: 'text', 'data-stepper': 'sm', inputmode: 'numeric', min: String(limits.min), max: String(limits.max), step: '1',
        value: String(value), 'aria-label': name, disabled,
    });
    input.addEventListener('change', () => {
        const typed = Math.round(Number(input.value));
        if (input.value.trim() === '' || !Number.isFinite(typed)) return;
        change((item) => { input.value = String(set(item, typed)); });
    });
    return input;
}

function startField(kind: ItemKind, item: TimestampedEvent, last: number, disabled: boolean): HTMLInputElement {
    return frameField(kind === 'event' ? 'Frame' : 'Start frame', item.frame, { min: 0, max: last }, disabled, (now, value) => {
        now.frame = Math.max(0, Math.min(last, value));
        if (kind === 'segment' && now.end_frame != null && now.end_frame <= now.frame) now.end_frame = Math.min(last + 1, now.frame + 1);
        return now.frame;
    });
}

const endField = (item: TimestampedEvent, last: number, disabled: boolean): HTMLInputElement =>
    frameField('End frame', item.end_frame ?? item.frame + 1, { min: item.frame + 1, max: last + 1 }, disabled, (now, value) => {
        now.end_frame = Math.max(now.frame + 1, Math.min(last + 1, value));
        return now.end_frame;
    });

function attributesForm(defs: AttributeDef[], kind: ItemKind, item: TimestampedEvent, disabled: boolean): AttributeForm {
    return renderAttributeForm(defs, item.values ?? {}, {
        disabled,
        idPrefix: `tli-${kind}`,
        onChange: (key, value) => change((now) => {
            const { [key]: _old, ...others } = now.values ?? {};
            now.values = isJson(value) ? { ...others, [key]: value } : others;
        }, 'timeline-edit'),
    });
}

const field = (name: string, control: HTMLElement): HTMLElement =>
    h('div', { class: 'vv-field' }, h('span', { class: 'vv-field-label' }, name), control);

function heading(kind: ItemKind, item: TimestampedEvent): HTMLElement {
    const [icon, name] = kind === 'event' ? ['fa-flag', 'Event'] : ['fa-ruler-horizontal', 'Segment'];
    return h('div', { class: 'vv-fields__head' },
        h('h2', { class: 'vv-heading' }, h('i', { class: `fas ${icon}`, 'aria-hidden': 'true' }), ` ${name} · ${taskByKey(item.task)?.name ?? item.task}`),
        h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', 'aria-label': 'Close the timeline item editor',
            onclick: () => pickItem(null),
        }, h('i', { class: 'fas fa-xmark', 'aria-hidden': 'true' })));
}

/** Show the one picked, or nothing. */
export function renderItemPanel(): void {
    const picked = pickedItem();
    host.hidden = !picked || !itemStore.loaded;
    if (!picked || !itemStore.loaded) {
        host.replaceChildren();
        shown = null;
        return;
    }
    const { kind, item } = picked;
    const disabled = !canMark();
    const last = frameNumber(lastIndex());
    const label = labelField(item, disabled);
    const start = startField(kind, item, last, disabled);
    const end = kind === 'segment' ? endField(item, last, disabled) : null;
    const defs = classAttributes(item.task, item.label);
    const form = defs.length ? attributesForm(defs, kind, item, disabled) : null;
    shown = { form, issues: h('div', { class: 'ma-field-issues', role: 'status' }) };
    host.replaceChildren(
        heading(kind, item),
        field('Class', label),
        h('div', { class: 'vv-field-row' }, field(kind === 'event' ? 'Frame' : 'Start frame', start), end ? field('End frame', end) : null),
        h('div', { class: 'vv-timeline-item__attrs' }, form ? form.element : h('p', { class: 'vv-muted' }, 'No attributes for this class.')),
        shown.issues,
        h('div', { class: 'vv-timeline-item__actions' }, h('button', {
            type: 'button', class: 'vf-btn vf-btn--sm vf-btn--danger', disabled, onclick: () => void deleteSelectedItem(),
        }, h('i', { class: 'fas fa-trash', 'aria-hidden': 'true' }), 'Delete')));
    enhanceSelect(label);
    enhanceStepper(start);
    if (end) enhanceStepper(end);
    showItemIssues();
}

/** Say what is wrong with the one picked: at the attribute it is about, or below them. */
export function showItemIssues(): void {
    const item = pickedItem()?.item;
    if (!shown || !item) return;
    const issues = itemStore.issues.filter((issue) => issue.task === item.task && issue.label === item.label);
    for (const { key } of shown.form ? classAttributes(item.task, item.label) : []) {
        const about = issues.filter((issue) => issue.field === key);
        const worst = about.find((issue) => issue.severity === 'blocking') ?? about.find((issue) => issue.severity === 'warning');
        shown.form?.setError(key, worst?.message ?? null);
    }
    shown.issues.replaceChildren(...issues.filter((issue) => !issue.field).map((issue) =>
        h('p', { class: `vf-flash vf-flash-${issue.severity === 'blocking' ? 'error' : 'note'}` }, issue.message)));
}
