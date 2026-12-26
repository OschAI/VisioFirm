/**
 * The project settings' Tasks & fields editor: the project.json document in a
 * visual builder and a typed JSON tab, with an impact preview for destructive
 * changes, custom grid columns, schema versions, templates, project.json
 * import/export and copy-from-project.
 */
import { api } from '../../core/api.js';
import { requireId } from '../../core/dom.js';
import { whileBusy } from '../../ui/busy.js';
import { copyFromProject, exportFile, importFile, saveAsTemplate } from './files.js';
import { addColumn, renderColumns } from './gridColumns.js';
import { addField, itemFieldsSection } from './itemFields.js';
import { initJsonTab, renderJsonTab, setTab } from './jsonTab.js';
import { readSchema, saveSchema } from './saving.js';
import { configure, missRuns, onSchemaChange, schema, takeRuns, type ProjectSchemaOptions } from './state.js';
import { renderStatus } from './status.js';
import { taskClassesSection } from './taskClasses.js';
import { renderVersions } from './versions.js';

function render(): void {
    if (schema.loaded) {
        requireId('task-count').textContent = String(schema.working.tasks.length);
        requireId('fields-outline').replaceChildren(itemFieldsSection(), taskClassesSection());
        renderColumns();
        renderVersions();
    }
    renderJsonTab();
    renderStatus();
}

export function initProjectSchema(options: ProjectSchemaOptions): void {
    const click = (id: string, run: () => void): void => requireId(id).addEventListener('click', run);
    click('schema-tab-builder', () => setTab('builder'));
    click('schema-tab-json', () => setTab('json'));
    click('schema-save', () => void saveSchema());
    click('schema-template', () => void saveAsTemplate());
    click('schema-export', exportFile);
    const copy = requireId<HTMLButtonElement>('schema-copy');
    copy.addEventListener('click', () => void whileBusy(copy, copyFromProject));
    click('field-add', () => void addField());
    click('column-add', () => void addColumn());
    const file = requireId<HTMLInputElement>('schema-import-file');
    click('schema-import', () => file.click());
    file.addEventListener('change', () => {
        const chosen = file.files?.[0];
        file.value = '';
        if (chosen) void importFile(chosen);
    });
    for (const id of ['schema-tab-builder', 'schema-tab-json']) requireId(id).classList.toggle('is-disabled', !options.writer);
    initJsonTab();
    onSchemaChange(render);
    configure(options);
    void readSchema();
    api.runs.list(options.project, { limit: 200 })
        .then(takeRuns, (error: unknown) => {
            console.error('Could not list the runs a column can read:', error);
            missRuns();
        });
}
