/** What the schema editor says: whether something is unsaved, which buttons work, and the last result. */
import { errorText, flash, flashRetry, requireId } from '../../core/dom.js';
import type { ProjectSchemaDocument } from '../../core/types.js';
import { MAX_COLUMNS } from './document.js';
import { edit, isEditable, isEdited, schema } from './state.js';

export function tell(text: string, kind: 'ok' | 'error' | 'note'): void {
    flash(requireId('schema-feedback'), text, kind);
}

export const tellError = (error: unknown): void => tell(errorText(error), 'error');

/** Say what failed, with a button to try it again. */
export const tellAgain = (what: string, error: unknown, run: () => void): void =>
    flashRetry(requireId('schema-feedback'), what, error, run);

/** Take the last result away; whether something is unsaved is said by the status alone. */
export const tellNothing = (): void => requireId('schema-feedback').replaceChildren();

/** Change the document in hand from the builder. */
export function change(how: (doc: ProjectSchemaDocument) => void): void {
    edit(how);
    tellNothing();
}

export function renderStatus(): void {
    const { loaded, saved, saving, working } = schema;
    const edited = loaded && isEdited();
    const status = requireId('schema-status');
    status.textContent = !loaded ? '' : edited ? 'Unsaved changes' : `Saved · version ${saved.version ?? 1}`;
    status.classList.toggle('is-dirty', edited);
    requireId<HTMLButtonElement>('schema-save').disabled = !isEditable() || saving || !edited;
    requireId<HTMLButtonElement>('field-add').disabled = !isEditable();
    requireId<HTMLButtonElement>('column-add').disabled = !isEditable() || working.columns.length >= MAX_COLUMNS;
}
