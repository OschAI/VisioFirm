/** Saving the schema in hand, and reading it again when another card changed the project. */
import { api, ApiError, SIGNED_OUT } from '../../core/api.js';
import { requireId } from '../../core/dom.js';
import { onSession } from '../../core/session.js';
import { latest } from '../../core/latest.js';
import type { ProjectSchemaDocument, SchemaImpact } from '../../core/types.js';
import { offerToAsk } from '../../ui/askForChange.js';
import { failedLine, loadingLine } from '../../ui/listState.js';
import { followJob, notifyError } from '../../ui/tray.js';
import { CHANGED_MEANWHILE, cleanDocument, clone } from './document.js';
import { askImpact, type Strategy } from './impactDialog.js';
import { askMerge } from './mergeDialog.js';
import type { Answers } from './merge.js';
import { parseJson } from './jsonTab.js';
import { catchUp, isBehind, isEdited, schema, setSaving, takeDocument, takeVersions } from './state.js';
import { change, tell, tellAgain, tellError, tellNothing } from './status.js';
import { versionsSay } from './versions.js';

/** Every reading of the schema: only the last one asked for counts. */
const readings = latest();
/** And of its versions. */
const lists = latest();

/** The document as the server takes it: its read-only media and setup must match the project's. */
export function documentToSave(doc: ProjectSchemaDocument): ProjectSchemaDocument {
    const { setup_type: setup } = schema.saved;
    const document = cleanDocument(doc);
    delete document.setup_type;
    return { ...document, media: schema.options.media, ...(setup && { setup_type: setup }) };
}

const NOT_TOGETHER = 'This was changed elsewhere too, and not all of your changes fit it. They are as you left them; Save changes asks what stays.';

const isImpact = (value: unknown): value is SchemaImpact[] => Array.isArray(value);

/** What the server says a save would do to work already done; null when that is not why it refused. */
function impactOf(error: unknown): SchemaImpact[] | null {
    if (!(error instanceof ApiError) || error.status !== 409 || !error.context?.requires_confirmation) return null;
    return isImpact(error.context.impact) ? error.context.impact : [];
}

function followRecompute(id: string): void {
    void api.jobs.get(id).then((job) => followJob(job, {
        noun: 'Recompute columns',
        icon: 'fa-table-columns',
        title: (status) => `Recomputing columns · ${Math.round(status.progress)}%`,
        done: () => ({ title: 'Columns recomputed' }),
        retry: () => {
            // Saving is what computes them again, and must not save what is only being tried.
            if (isEdited()) tell('Save your changes first: that computes the columns again.', 'note');
            else void saveSchema();
        },
    })).catch((): undefined => undefined);
}

/** Put what is in hand on top of what others stored, asking what only a person can say; false when that is left. */
async function settle(): Promise<boolean> {
    let answers: Answers = new Map();
    for (let open = catchUp(); open; open = catchUp(answers)) {
        const given = await askMerge(open);
        if (!given) return false;
        answers = new Map([...answers, ...given]);
    }
    return true;
}

export async function saveSchema(strategy?: Strategy): Promise<void> {
    if (schema.saving || !parseJson()) return;
    if (isBehind() && !await settle()) return;
    setSaving(true);
    const sent = clone(schema.working);
    let refusal: unknown;
    try {
        const result = await api.schema.update(schema.options.project, {
            document: documentToSave(sent), confirm: Boolean(strategy), ...(strategy && { strategy }),
        }, schema.saved.version);
        readings.begin();  // what was read before it is old
        takeDocument(result.document, sent);
        tellNothing();
        if (result.recompute_job_id) followRecompute(result.recompute_job_id);
        schema.options.onSaved?.();
        void loadVersions();
        return;
    } catch (error) {
        refusal = error;
    } finally {
        setSaving(false);
    }
    if (refusal instanceof ApiError && refusal.status === 412) {
        if (await readSchema() && await settle()) tell(CHANGED_MEANWHILE, 'note');
        return;
    }
    const impact = impactOf(refusal);
    if (impact) {
        const choice = await askImpact(impact, refusal instanceof Error ? refusal.message : '');
        if (choice) await saveSchema(choice);
        return;
    }
    if (await offerToAsk(schema.options.project, refusal)) {
        tell('Not saved: the class list is locked. Put its classes back as they were to save the rest.', 'note');
        return;
    }
    tellError(refusal);
    // Of a session that ended, the page has a note of its own.
    if (refusal instanceof ApiError && refusal.code === SIGNED_OUT) return;
    notifyError('Could not save the schema', refusal);
}

/**
 * Change the document by a dialog that has a Save of its own: it is stored at
 * once. Beside something else that is unsaved it waits with that for Save changes.
 */
export function changeAndSave(how: (doc: ProjectSchemaDocument) => void): void {
    const alone = !isEdited();
    change(how);
    if (alone) void saveSchema();
}

onSession((isOut) => { if (!isOut && requireId('schema-feedback').textContent?.includes('signed out')) tellNothing(); });

async function loadVersions(): Promise<void> {
    const isLatest = lists.begin();
    if (!schema.versions.length) versionsSay(loadingLine('the versions'));
    try {
        const versions = await api.schema.versions(schema.options.project);
        if (isLatest()) takeVersions(versions);
    } catch (error) {
        console.error('Could not load the schema versions:', error);
        if (isLatest()) versionsSay(failedLine('the versions', () => void loadVersions()));
    }
}

/** Read the schema, or read it again after a change made elsewhere; false when it could not be, which is told. */
export async function readSchema(): Promise<boolean> {
    const isLatest = readings.begin();
    const outline = requireId('fields-outline');
    if (!schema.loaded) outline.replaceChildren(loadingLine('the fields'));
    try {
        const fresh = await api.schema.get(schema.options.project);
        if (!isLatest()) return true;
        takeDocument(fresh);
        if (isBehind() && !schema.typed) tell(NOT_TOGETHER, 'note');
        void loadVersions();
        return true;
    } catch (error) {
        if (isLatest() && !schema.loaded) outline.replaceChildren();
        // Saved from here, a schema read before that change would take it back.
        if (isLatest()) tellAgain('Could not read the schema', error, () => void readSchema());
        return false;
    }
}
