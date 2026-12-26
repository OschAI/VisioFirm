/** The dialog that defines a column of the image list. */
import { h } from '../../core/dom.js';
import type { ColumnDoc, ColumnSource, ProjectSchemaDocument } from '../../core/types.js';
import { COLUMN_FORMATS, SOURCE_LABELS } from '../../ui/fields/schema.js';
import { BUILTIN_KEYS } from '../browser/columns.js';
import { sourceFields } from './columnSource.js';
import { checkbox, checkRow, labelled, openForm, selectField, textField, type Entry } from './formDialog.js';

const SOURCES: ReadonlyArray<readonly [ColumnSource['type'], string]> = [
    ['field', SOURCE_LABELS.field], ['meta', SOURCE_LABELS.meta], ['count', SOURCE_LABELS.count],
    ['agreement', SOURCE_LABELS.agreement], ['aggregate', SOURCE_LABELS.aggregate], ['prediction', SOURCE_LABELS.prediction],
];

/** Ask for a column of `doc`, new without `column`; undefined when the dialog is left. */
export function openColumnDialog(doc: ProjectSchemaDocument, column: ColumnDoc | null): Promise<ColumnDoc | undefined> {
    const name = textField('Column name', column?.name ?? '', { required: true, placeholder: 'Pedestrians' });
    const key = textField('Column key', column?.key ?? '', { spellcheck: 'false', placeholder: 'auto from the name' });
    const type = selectField('Column source', SOURCES, column?.source.type ?? 'count');
    const source = sourceFields(doc, column?.source, column?.source.type ?? 'count');
    type.addEventListener('change', () => source.show(SOURCES.find(([value]) => value === type.value)?.[0] ?? 'count'));
    const format = selectField('Format', [['', 'Derive from the source'], ...COLUMN_FORMATS.map((value): Entry => [value, value])], column?.format ?? '');
    const sortable = checkbox('Sortable', column?.sortable !== false);
    const filterable = checkbox('Filterable', column?.filterable !== false);
    const inGrid = checkbox('Show in the grid', column?.show_in_grid !== false);
    const inEditor = checkbox('Show in the editor', column?.show_in_editor === true);

    const readKey = (): string => {
        const typed = key.value.trim();
        if (!typed) return column?.key ?? '';
        if (!/^[a-z0-9][a-z0-9_-]{0,63}$/.test(typed)) {
            throw new Error('The key is lowercase letters, digits, _ or -, starting with a letter or digit');
        }
        if (BUILTIN_KEYS.has(typed)) throw new Error(`"${typed}" is a built-in column; choose another key`);
        if (typed !== column?.key && doc.columns.some((other) => other.key === typed)) {
            throw new Error(`A column already uses the key "${typed}"`);
        }
        return typed;
    };
    return openForm({
        title: column ? `Edit ${column.name}` : 'Add a column',
        intro: 'Custom columns are computed from the project and kept up to date on every save.',
        content: h('div', { class: 'vf-sdialog__grid' },
            labelled('Name', name),
            labelled('Key', key, column ? 'The column key stays stable.' : 'Optional: derived from the name.'),
            labelled('Source', type),
            source.element,
            labelled('Format', format, 'How the value is shown and sorted.'),
            checkRow('Sortable', sortable), checkRow('Filterable', filterable),
            checkRow('Show in the grid', inGrid), checkRow('Show in the editor', inEditor)),
        submit: column ? 'Save column' : 'Add column',
        focus: name,
        read: () => {
            const columnName = name.value.trim();
            if (!columnName) throw new Error('Name the column');
            return {
                ...column, source: source.read(), key: readKey(), name: columnName,
                format: COLUMN_FORMATS.find((value) => value === format.value) ?? null,
                sortable: sortable.checked, filterable: filterable.checked, show_in_grid: inGrid.checked, show_in_editor: inEditor.checked,
            };
        },
    });
}
