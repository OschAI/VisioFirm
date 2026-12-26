/** The item fields of the builder: listed, added, changed and removed. */
import { h } from '../../core/dom.js';
import type { AttributeDef, ProjectSchemaDocument } from '../../core/types.js';
import { attributeLabel } from '../../ui/fields/index.js';
import { openFieldDialog } from './fieldDialog.js';
import { fieldLine, iconButton, weightInput } from './outlineParts.js';
import { changeAndSave } from './saving.js';
import { schema } from './state.js';
import { change, tell } from './status.js';

const ask = (title: string, defn: AttributeDef): Promise<AttributeDef | undefined> => openFieldDialog({
    title, defn, mode: 'item', video: schema.options.media === 'video',
    siblings: schema.working.fields.filter(({ key }) => key !== defn.key), tasks: schema.working.tasks,
});

export async function addField(): Promise<void> {
    const added = await ask('Add an item field', { key: '', type: 'text' });
    if (added) changeAndSave((doc) => doc.fields.push(added));
}

function setWeight(doc: ProjectSchemaDocument, key: string, weight: number | undefined): void {
    doc.field_weights ??= {};
    if (weight === undefined) delete doc.field_weights[key];
    else doc.field_weights[key] = weight;
}

/** What names a field by its key follows it to the new one. */
function followKey(doc: ProjectSchemaDocument, from: string, to: string): void {
    const weight = doc.field_weights?.[from];
    if (weight !== undefined) {
        setWeight(doc, from, undefined);
        setWeight(doc, to, weight);
    }
    for (const { source } of doc.columns) if (source.type === 'field' && source.field === from) source.field = to;
    for (const field of doc.fields) if (field.show_if?.field === from) field.show_if = { ...field.show_if, field: to };
}

async function editField(defn: AttributeDef): Promise<void> {
    const updated = await ask(`Edit field · ${attributeLabel(defn.key)}`, defn);
    if (!updated) return;
    const at = schema.working.fields.findIndex(({ key }) => key === defn.key);
    if (at < 0) {
        tell(`The field ${defn.key} is gone meanwhile, so nothing was changed.`, 'error');
        return;
    }
    changeAndSave((doc) => {
        doc.fields[at] = updated;
        if (updated.key !== defn.key) followKey(doc, defn.key, updated.key);
    });
}

function removeField(key: string): void {
    change((doc) => {
        doc.fields = doc.fields.filter((field) => field.key !== key);
        setWeight(doc, key, undefined);
    });
}

/** The section of the item fields, of the document in hand. */
export function itemFieldsSection(): HTMLElement {
    const { fields, field_weights: weights } = schema.working;
    const rows = fields.map((defn) => h('div', { class: 'vf-outline-row', 'data-field': defn.key },
        ...fieldLine(defn, true),
        weightInput(defn.key, weights?.[defn.key], (weight) => change((doc) => setWeight(doc, defn.key, weight))),
        iconButton('fa-pen', `Edit ${defn.key}`, 'Edit field', () => void editField(defn)),
        iconButton('fa-trash', `Remove ${defn.key}`, 'Remove field', () => removeField(defn.key))));
    return h('section', { class: 'vf-outline-section' },
        h('div', { class: 'vf-outline-head' },
            h('h4', {}, 'Item fields', h('span', { class: 'vf-ts__count' }, String(fields.length))),
            h('span', { class: 'vf-hint' }, 'Typed data beside the annotations, on every item.')),
        rows.length ? h('div', { class: 'vf-outline-list' }, ...rows)
            : h('p', { class: 'vf-muted' }, 'No item fields yet. Add one for time of day, pick status, a count…'));
}
