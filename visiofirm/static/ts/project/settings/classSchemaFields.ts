/** The fields of the class dialog: one row per attribute and, on a keypoints task, a skeleton preset or its JSON. */
import { h } from '../../core/dom.js';
import { keyLabel } from '../../core/keys.js';
import type { AttributeDef, Media, Skeleton } from '../../core/types.js';
import { FIELD_TYPE_LABELS } from '../../ui/fields/schema.js';
import { initSelects } from '../../ui/select.js';
import { readSkeleton } from '../schema/document.js';
import type { ClassParts } from '../schema/merge.js';

const TYPES: ReadonlyArray<readonly [AttributeDef['type'], string]> = [
    ['select', 'Select'],
    ['multi', 'Multi-select'],
    ['bool', 'Checkbox'],
    ['number', 'Number'],
    ['text', 'Text'],
];

type Entry = readonly [value: string, text: string];

function select(label: string, options: readonly Entry[], value: string): HTMLSelectElement {
    const element = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': label });
    for (const [optionValue, text] of options) {
        const option = h('option', { value: optionValue }, text);
        option.selected = optionValue === value;
        element.append(option);
    }
    return element;
}

const entriesOf = (text: string): string[] => text.split(',').map((item) => item.trim()).filter(Boolean);

function parseDefault({ key, type }: AttributeDef, raw: string): unknown {
    const text = raw.trim();
    if (text === '') return undefined;
    if (type === 'bool' || type === 'boolean') {
        if (text === 'true' || text === '1') return true;
        if (text === 'false' || text === '0') return false;
        throw new Error(`Default of ${key} must be true or false`);
    }
    if (type === 'number' || type === 'count' || type === 'rating') {
        const value = Number(text);
        if (!Number.isFinite(value)) throw new Error(`Default of ${key} must be a number`);
        return value;
    }
    return type === 'multi' ? entriesOf(text) : text;
}

function defaultText(value: unknown): string {
    if (value === undefined || value === null) return '';
    return Array.isArray(value) ? value.join(', ') : String(value);
}

/** One attribute of the table; `read` throws what is wrong with it. */
interface AttributeRow {
    element: HTMLElement;
    read(): AttributeDef;
}

function attributeRow(defn: AttributeDef, video: boolean, remove: () => void): AttributeRow {
    const text = (label: string, value: string, placeholder = '') => h('input', {
        type: 'text', class: 'vf-input', 'aria-label': label, value, placeholder, autocomplete: 'off',
    });
    // A type that is not among those offered here stays what it is.
    const known = TYPES.some(([value]) => value === defn.type);
    const type = select('Attribute type', known ? TYPES : [...TYPES, [defn.type, FIELD_TYPE_LABELS[defn.type] ?? defn.type]], defn.type);
    const key = text('Name', defn.key);
    const options = text('Values', (defn.options ?? []).join(', '), 'a, b, c');
    const shownOptions = options.value;
    const preset = text('Default', defaultText(defn.default), 'optional');
    const required = h('input', { type: 'checkbox', class: 'vf-check', 'aria-label': 'Required' });
    required.checked = Boolean(defn.required);
    const hotkey = select('Hotkey', [['', 'None'], ...[...'123456789'].map((digit): Entry => [digit, keyLabel(`alt+${digit}`)])], defn.hotkey ?? '');
    const shownHotkey = hotkey.value;
    const scope = select('Scope', [['frame', 'Frame'], ['track', 'Track']], defn.scope ?? 'frame');
    const hasOptions = (): boolean => type.value === 'select' || type.value === 'multi';
    const showOptions = (): void => { options.disabled = options.hidden = !hasOptions(); };
    type.addEventListener('change', showOptions);
    showOptions();
    const element = h('tr', { 'data-key': defn.key },
        h('td', {}, key),
        h('td', {}, type),
        h('td', { class: 'vf-schema-options' }, options),
        ...[preset, required, hotkey, ...(video ? [scope] : [])].map((control) => h('td', { class: 'vf-schema-more' }, control)),
        h('td', {}, h('button', {
            type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', 'aria-label': 'Remove attribute',
            'data-tip': 'Remove attribute', onclick: remove,
        }, h('i', { class: 'fas fa-trash', 'aria-hidden': 'true' }))));
    initSelects(element);
    return {
        element,
        read: () => {
            const read = TYPES.find(([value]) => value === type.value)?.[0] ?? defn.type;
            const retyped = read !== defn.type;
            // The table shows some of an attribute's settings: the others stay, unless they were for another type.
            const out: AttributeDef = { ...defn, key: key.value.trim().replace(/\s+/g, '_'), type: read, required: required.checked };
            if (retyped) for (const setting of ['min', 'max', 'pattern', 'tolerance', 'derive'] as const) delete out[setting];
            if (!hasOptions()) out.options = [];
            else if (retyped || options.value !== shownOptions) out.options = entriesOf(options.value);
            if (!out.key) throw new Error('Every attribute needs a name');
            if (hasOptions() && !out.options?.length) throw new Error(`Attribute ${out.key} needs values`);
            if (hotkey.value !== shownHotkey) out.hotkey = hotkey.value || undefined;
            if (video) out.scope = scope.value === 'track' ? 'track' : 'frame';
            if (retyped || preset.value !== defaultText(defn.default)) out.default = parseDefault(out, preset.value);
            return out;
        },
    };
}

/** A part of the dialog, and what it says; `read` throws what is wrong with it. */
export interface Section<T> {
    element: HTMLElement;
    read(): T;
}

function attributesSection(attributes: readonly AttributeDef[], video: boolean): Section<AttributeDef[]> {
    const rows = new Set<AttributeRow>();
    const body = h('tbody');
    const add = (defn: AttributeDef): void => {
        const row = attributeRow(defn, video, () => {
            row.element.remove();
            rows.delete(row);
        });
        rows.add(row);
        body.append(row.element);
    };
    attributes.forEach(add);
    const table = h('table', { class: 'vf-schema-table' },
        h('thead', {}, h('tr', {}, ...['Name', 'Type', 'Values'].map((title) => h('th', {}, title)),
            ...['Default', 'Required', 'Hotkey', ...(video ? ['Scope'] : [])].map((title) => h('th', { class: 'vf-schema-more' }, title)),
            h('th', {}, h('span', { class: 'vf-sr-only' }, 'Actions')))),
        body);
    const more = h('button', { type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', onclick: () => fold(!table.classList.contains('is-folded')) }, 'More settings');
    const fold = (folded: boolean): void => {
        table.classList.toggle('is-folded', folded);
        more.setAttribute('aria-expanded', String(!folded));
    };
    fold(!attributes.some((defn) => defn.required || defn.hotkey || defn.scope === 'track' || defaultText(defn.default)));
    return {
        element: h('section', { class: 'vf-schema-attributes' },
            h('h3', {}, 'Attributes'),
            h('p', { class: 'vf-hint' },
                'Shown in the editor when an object of this class is selected. Alt+1–9 toggles a checkbox or cycles a select with that hotkey.'),
            table,
            h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm', onclick: () => add({ key: '', type: 'text', options: [] }),
            }, h('i', { class: 'fas fa-plus', 'aria-hidden': 'true' }), 'Add attribute'), more),
        read: () => [...rows].map((row) => row.read()),
    };
}

type Template = Skeleton | 'coco17' | null;

/** The template a skeleton comes from: none, the COCO person by its name, or its own JSON. */
function templateOf(skeleton: Template): '' | 'coco17' | 'custom' {
    if (!skeleton) return '';
    if (skeleton === 'coco17') return skeleton;
    return skeleton.name === 'COCO person' && skeleton.points.length === 17 ? 'coco17' : 'custom';
}

function skeletonSection(skeleton: Template): Section<Template> {
    const template = select('Skeleton template', [
        ['', 'None'], ['coco17', 'COCO person (17 keypoints)'], ['custom', 'Custom JSON'],
    ], templateOf(skeleton));
    const json = h('textarea', {
        class: 'vf-input vf-schema-skeleton-json', 'aria-label': 'Skeleton JSON', spellcheck: 'false', rows: '8',
    }, JSON.stringify(skeleton && skeleton !== 'coco17' ? skeleton : { name: 'Custom skeleton', points: [{ name: 'point_1' }], edges: [], flip: [] }, null, 2));
    const showJson = (): void => { json.hidden = template.value !== 'custom'; };
    template.addEventListener('change', showJson);
    showJson();
    return {
        element: h('section', { class: 'vf-schema-skeleton' },
            h('h3', {}, 'Keypoint skeleton'),
            h('p', { class: 'vf-hint' },
                'Joints in placement order with optional per-point colours, edges between indices and L/R flip pairs.'),
            template, json),
        read: () => {
            if (template.value !== 'custom') return template.value === 'coco17' ? 'coco17' : null;
            if (!json.value.trim()) throw new Error('Skeleton JSON is empty');
            return readSkeleton(json.value);
        },
    };
}

/** The dialog's fields, filled in with a class's schema. */
export function schemaFields({ media, taskType }: { media: Media; taskType: string }, { attributes: defs, skeleton: template }: ClassParts): Section<ClassParts> {
    const attributes = attributesSection(defs, media === 'video');
    const skeleton = taskType === 'keypoints' ? skeletonSection(template ?? null) : null;
    return {
        element: h('div', { class: 'vf-modal-body' }, attributes.element, skeleton?.element),
        read: () => ({ attributes: attributes.read(), ...(skeleton && { skeleton: skeleton.read() }) }),
    };
}
