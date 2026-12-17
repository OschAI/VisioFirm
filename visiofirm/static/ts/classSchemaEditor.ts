/**
 * Project settings' editor for one class's attribute schema and keypoint skeleton.
 *
 * A modal dialog with one row per attribute (key, type, options, default,
 * required, hotkey, scope) and, on a keypoints task, a skeleton preset or
 * template JSON. Saving goes through PUT .../classes/{class}/schema, so the
 * server validates every definition and value.
 */
import { keyLabel } from './keys.js';
import { api } from './api.js';
import { errorText, h } from './dom.js';
import { initSelects } from './ui/select.js';
import type { AttributeDef, ClassSchema, Media, Skeleton } from './types.js';

export interface ClassSchemaEditorOptions {
    project: string;
    taskKey: string;
    taskType: string;
    media: Media;
    className: string;
    schema: ClassSchema;
    onSaved: (schema: ClassSchema) => void;
}

const TYPES: Array<[AttributeDef['type'], string]> = [
    ['select', 'Select'],
    ['multi', 'Multi-select'],
    ['bool', 'Checkbox'],
    ['number', 'Number'],
    ['text', 'Text'],
];

function select(label: string, options: Array<[string, string]>, value: string): HTMLSelectElement {
    const element = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': label });
    for (const [optionValue, text] of options) {
        const option = h('option', { value: optionValue }, text);
        option.selected = optionValue === value;
        element.append(option);
    }
    return element;
}

function parseDefault(defn: AttributeDef, raw: string): unknown {
    const text = raw.trim();
    if (text === '') return undefined;
    if (defn.type === 'bool') {
        if (text === 'true' || text === '1') return true;
        if (text === 'false' || text === '0') return false;
        throw new Error(`Default of ${defn.key} must be true or false`);
    }
    if (defn.type === 'number') {
        const value = Number(text);
        if (!Number.isFinite(value)) throw new Error(`Default of ${defn.key} must be a number`);
        return value;
    }
    if (defn.type === 'multi') {
        return text.split(',').map((item) => item.trim()).filter(Boolean);
    }
    return text;
}

function defaultText(value: unknown): string {
    if (value === undefined || value === null) return '';
    if (Array.isArray(value)) return value.join(', ');
    if (typeof value === 'boolean') return value ? 'true' : 'false';
    return String(value);
}

function looksLikeCoco(skeleton: Skeleton | null): 'coco17' | 'custom' | '' {
    if (!skeleton) return '';
    if (skeleton.name === 'COCO person' && skeleton.points.length === 17) return 'coco17';
    return 'custom';
}

function attributeRow(defn: AttributeDef, video: boolean, remove: () => void): HTMLTableRowElement {
    const type = select('Attribute type', TYPES as Array<[string, string]>, defn.type);
    const key = h('input', { type: 'text', class: 'vf-input', 'aria-label': 'Key', value: defn.key, autocomplete: 'off' });
    const options = h('input', {
        type: 'text', class: 'vf-input', 'aria-label': 'Options', value: (defn.options ?? []).join(', '),
        placeholder: 'a, b, c', autocomplete: 'off',
    });
    const defaultInput = h('input', {
        type: 'text', class: 'vf-input', 'aria-label': 'Default',
        value: defaultText(defn.default), placeholder: 'optional', autocomplete: 'off',
    });
    const required = h('input', { type: 'checkbox', class: 'vf-check', 'aria-label': 'Required' });
    required.checked = Boolean(defn.required);
    const hotkey = select('Hotkey', [
        ['', 'None'], ...[...'123456789'].map((digit): [string, string] => [digit, keyLabel(`alt+${digit}`)]),
    ], defn.hotkey ?? '');
    const scope = select('Scope', [['frame', 'Frame'], ['track', 'Track']], defn.scope ?? 'frame');
    const updateOptionState = (): void => {
        const needsOptions = type.value === 'select' || type.value === 'multi';
        options.disabled = !needsOptions;
        options.hidden = !needsOptions;
    };
    type.addEventListener('change', updateOptionState);
    updateOptionState();
    const deleteButton = h('button', {
        type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', 'aria-label': 'Remove attribute',
        'data-tip': 'Remove attribute', onclick: remove,
    }, h('i', { class: 'fas fa-trash', 'aria-hidden': 'true' }));

    const row = h('tr', {},
        h('td', {}, key),
        h('td', {}, type),
        h('td', { class: 'vf-schema-options' }, options),
        h('td', {}, defaultInput),
        h('td', {}, required),
        h('td', {}, hotkey),
        video ? h('td', {}, scope) : null,
        h('td', {}, deleteButton)) as HTMLTableRowElement;
    row.dataset.key = defn.key;
    initSelects(row);
    return row;
}

function readRow(row: HTMLTableRowElement, video: boolean): AttributeDef {
    const inputs = row.querySelectorAll<HTMLInputElement>('input.vf-input');
    const key = inputs[0].value.trim();
    if (!key) throw new Error('Every attribute needs a key');
    const selects = row.querySelectorAll<HTMLSelectElement>('select');
    const type = selects[0].value as AttributeDef['type'];
    const optionsText = inputs[1].value;
    const options = type === 'select' || type === 'multi'
        ? optionsText.split(',').map((item) => item.trim()).filter(Boolean) : [];
    if ((type === 'select' || type === 'multi') && !options.length) {
        throw new Error(`Attribute ${key} needs options`);
    }
    const required = row.querySelector<HTMLInputElement>('input.vf-check')?.checked ?? false;
    const defn: AttributeDef = { key, type, options, required };
    const hotkey = selects[1].value;
    if (hotkey) defn.hotkey = hotkey;
    if (video) defn.scope = selects[2].value as AttributeDef['scope'];
    const value = parseDefault(defn, inputs[2].value);
    if (value !== undefined) defn.default = value;
    return defn;
}

/** Open the dialog for one class; resolves once it closes. */
export function openClassSchemaEditor(options: ClassSchemaEditorOptions): void {
    const schema = options.schema;
    const video = options.media === 'video';
    const body = h('div', { class: 'vf-modal-body' });
    const errorLine = h('p', { class: 'vf-flash vf-flash-error', role: 'alert', hidden: true });

    // ------------------------------------------------------------ attributes
    const tbody = h('tbody');
    const addRow = (defn: AttributeDef): void => {
        const row = attributeRow(defn, video, () => row.remove());
        tbody.append(row);
        initSelects(row);
    };
    for (const defn of schema.attributes) addRow(defn);
    const addButton = h('button', {
        type: 'button', class: 'vf-btn vf-btn--sm',
        onclick: () => addRow({ key: '', type: 'text', options: [] }),
    }, h('i', { class: 'fas fa-plus', 'aria-hidden': 'true' }), 'Add attribute');
    const attrHead = h('tr', {},
        h('th', {}, 'Key'), h('th', {}, 'Type'), h('th', {}, 'Options'), h('th', {}, 'Default'),
        h('th', {}, 'Required'), h('th', {}, 'Hotkey'), video ? h('th', {}, 'Scope') : null,
        h('th', {}, h('span', { class: 'vf-sr-only' }, 'Actions')));
    body.append(
        h('section', { class: 'vf-schema-attributes' },
            h('h3', {}, 'Attributes'),
            h('p', { class: 'vf-hint' },
                'Shown in the editor when an object of this class is selected. Alt+1–9 toggles a checkbox or cycles a select with that hotkey.'),
            h('table', { class: 'vf-schema-table' }, h('thead', {}, attrHead), tbody),
            addButton),
    );

    // -------------------------------------------------------------- skeleton
    let skeletonSelect: HTMLSelectElement | null = null;
    let skeletonJson: HTMLTextAreaElement | null = null;
    if (options.taskType === 'keypoints') {
        const current = looksLikeCoco(schema.skeleton);
        skeletonSelect = select('Skeleton template', [
            ['', 'None'], ['coco17', 'COCO person (17 keypoints)'], ['custom', 'Custom JSON'],
        ], current);
        skeletonJson = h('textarea', {
            class: 'vf-input vf-schema-skeleton-json', 'aria-label': 'Skeleton JSON',
            spellcheck: 'false', rows: '8',
        }, JSON.stringify(schema.skeleton ?? {
            name: 'Custom skeleton', points: [{ name: 'point_1' }], edges: [], flip: [],
        }, null, 2));
        skeletonJson.hidden = current !== 'custom';
        skeletonSelect.addEventListener('change', () => {
            if (skeletonJson) skeletonJson.hidden = skeletonSelect?.value !== 'custom';
        });
        body.append(
            h('section', { class: 'vf-schema-skeleton' },
                h('h3', {}, 'Keypoint skeleton'),
                h('p', { class: 'vf-hint' },
                    'Joints in placement order with optional per-point colours, edges between indices and L/R flip pairs.'),
                skeletonSelect,
                skeletonJson),
        );
    }

    // ---------------------------------------------------------------- dialog
    const titleId = 'vf-schema-title';
    const dialog = h('dialog', { class: 'vf-dialog vf-schema-dialog', 'aria-labelledby': titleId });
    const save = h('button', { type: 'submit', class: 'vf-btn vf-btn--primary' }, 'Save schema');
    const cancel = h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close() }, 'Cancel');
    const form = h('form', { class: 'vf-modal-form' },
        h('div', { class: 'vf-dialog__head' },
            h('div', {},
                h('h2', { id: titleId }, `Attributes and skeleton · ${options.className}`),
                h('p', {}, 'What the editor asks for each object of this class.'))),
        body,
        errorLine,
        h('div', { class: 'vf-modal-actions' }, cancel, save));
    dialog.append(form);
    dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(); });
    dialog.addEventListener('close', () => dialog.remove());

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        errorLine.hidden = true;
        errorLine.textContent = '';
        save.disabled = true;
        try {
            const attributes = Array.from(tbody.querySelectorAll<HTMLTableRowElement>('tr'))
                .map((row) => readRow(row, video));
            const payload: { attributes: AttributeDef[]; skeleton?: Skeleton | string | null } = { attributes };
            if (options.taskType === 'keypoints' && skeletonSelect) {
                const choice = skeletonSelect.value;
                if (choice === '') payload.skeleton = null;
                else if (choice === 'coco17') payload.skeleton = 'coco17';
                else if (skeletonJson) {
                    const raw = skeletonJson.value.trim();
                    if (!raw) throw new Error('Skeleton JSON is empty');
                    try {
                        payload.skeleton = JSON.parse(raw) as Skeleton;
                    } catch {
                        throw new Error('Skeleton JSON is not valid JSON');
                    }
                }
            }
            const saved = await api.projects.setClassSchema(
                options.project, options.className, payload, options.taskKey,
            );
            dialog.close();
            options.onSaved(saved);
        } catch (error) {
            errorLine.textContent = errorText(error);
            errorLine.hidden = false;
            initSelects(body);
        } finally {
            save.disabled = false;
        }
    });

    document.body.append(dialog);
    initSelects(dialog);
    dialog.showModal();
    dialog.querySelector<HTMLElement>('.vf-schema-dialog input, .vf-schema-dialog button')?.focus();
}
