/** Taking a schema elsewhere and from elsewhere: a project.json, another project, a template. */
import { api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import type { Media, ProjectSchemaDocument } from '../../core/types.js';
import { notify, notifyError } from '../../ui/tray.js';
import { clone, documentText, readDocument } from './document.js';
import { labelled, openForm, selectField, textField, type Entry } from './formDialog.js';
import { parseJson } from './jsonTab.js';
import { documentToSave } from './saving.js';
import { replaceDocument, schema, showTab, viewVersion } from './state.js';
import { tell, tellError } from './status.js';

/** Put a document from elsewhere in the builder, as one of this project; nothing is saved yet. */
function bring({ tasks, fields, columns, field_weights: weights }: ProjectSchemaDocument, done: string): void {
    viewVersion(null);
    replaceDocument({
        media: schema.options.media, setup_type: schema.saved.setup_type ?? null,
        ...clone({ tasks, fields, columns, field_weights: weights ?? {} }),
    });
    showTab('builder');
    tell(`${done} Review it, then save.`, 'note');
}

export async function importFile(file: File): Promise<void> {
    try {
        bring(readDocument(await file.text()), `Imported ${file.name}.`);
    } catch (error) {
        tellError(error);
        notifyError('Could not import project.json', error);
    }
}

export function exportFile(): void {
    if (!parseJson()) return;
    const blob = new Blob([documentText(documentToSave(schema.working))], { type: 'application/json' });
    const link = h('a', { href: URL.createObjectURL(blob), download: 'project.json' });
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 30_000);
}

function mediaOf(setup: string): Media {
    if (setup.includes('Video')) return 'video';
    return setup === '3D Scene' ? 'scene' : 'image';
}

/** Copy the schema of another project of the same media. */
export async function copyFromProject(): Promise<void> {
    const { project, media } = schema.options;
    let names: string[];
    try {
        const projects = await api.projects.list();
        names = projects.filter((other) => other.name !== project && mediaOf(other.setup_type) === media).map(({ name }) => name);
    } catch (error) {
        notifyError('Could not list the projects', error);
        return;
    }
    const source = selectField('Source project',
        names.length ? names.map((name): Entry => [name, name]) : [['', 'No other project has this media']], names[0] ?? '');
    const copied = await openForm({
        title: 'Copy from a project',
        intro: 'Replaces this project\'s tasks, fields and columns in the editor. Nothing changes until you save.',
        content: h('div', { class: 'vf-sdialog__grid' }, labelled('Project', source)),
        submit: 'Copy schema',
        ready: names.length > 0,
        read: () => api.schema.get(source.value),
    });
    if (copied) bring(copied, `Copied the schema from ${source.value}.`);
}

export async function saveAsTemplate(): Promise<void> {
    if (!parseJson()) return;
    const name = textField('Template name', schema.options.project, { maxlength: '120', required: true });
    const description = h('textarea', {
        class: 'vf-input', rows: '3', maxlength: '1000', 'aria-label': 'Description', placeholder: 'What is this starting point for?',
    });
    await openForm({
        title: 'Save as template',
        intro: 'Anyone in your workspace can start a new project from it on the new-project page.',
        content: h('div', { class: 'vf-sdialog__grid' }, labelled('Name', name), labelled('Description', description)),
        submit: 'Save template',
        focus: name,
        read: async () => {
            if (!name.value.trim()) throw new Error('Name the template');
            const document = documentToSave(schema.working);
            delete document.setup_type;
            try {
                const created = await api.templates.create({ name: name.value.trim(), description: description.value.trim(), document });
                notify({ tone: 'ok', title: `Saved the "${created.name}" template` });
            } catch (error) {
                notifyError('Could not save the template', error);
                throw error;
            }
        },
    });
}
