/** The JSON tab: the document in hand as text to edit, or an old version to read. */
import { api } from '../../core/api.js';
import { errorText, h, requireId } from '../../core/dom.js';
import { latest } from '../../core/latest.js';
import type { ProjectSchemaDocument } from '../../core/types.js';
import { documentText, readDocument } from './document.js';
import { replaceDocument, schema, setTyped, showTab, viewVersion, type SchemaTab } from './state.js';
import { tell, tellError } from './status.js';

const area = (): HTMLTextAreaElement => requireId<HTMLTextAreaElement>('schema-json');

/** The text last put in the tab, and the document it is of: another text there is what a person typed. */
let shown = '';
let held: ProjectSchemaDocument | null = null;

function show(text: string): void {
    shown = text;
    held = schema.working;
    area().value = text;
    requireId('schema-json-error').hidden = true;
}

/** Whether something typed in the tab is not in hand yet. */
const isTyped = (): boolean => schema.tab === 'json' && schema.viewing === null && area().value !== shown;

/** Take what was typed in hand; false, saying why, when it is no document. */
export function parseJson(): boolean {
    if (!isTyped()) return true;
    const text = area().value;
    const problem = requireId('schema-json-error');
    try {
        const doc = readDocument(text);
        [shown, held] = [text, doc];
        replaceDocument(doc);
        problem.hidden = true;
        return true;
    } catch (error) {
        problem.textContent = `Invalid JSON: ${errorText(error)}`;
        problem.hidden = false;
        return false;
    }
}

/** Old versions asked for: one that comes once another tab is open is not shown. */
const views = latest();

/** Go to a tab; the JSON stays when it is no document. */
export function setTab(tab: SchemaTab): void {
    if (tab === schema.tab) return;
    views.begin();
    if (tab === 'json') show(documentText(schema.working));
    else if (!parseJson()) return;
    else viewVersion(null);
    showTab(tab);
}

/** Read an old version. */
export async function openVersion(version: number): Promise<void> {
    const isLatest = views.begin();
    try {
        const text = JSON.stringify(await api.schema.get(schema.options.project, version), null, 2);
        if (!isLatest()) return;
        viewVersion(version);
        show(text);
        showTab('json');
        tell(`Showing version ${version}.`, 'note');
    } catch (error) {
        if (isLatest()) tellError(error);
    }
}

function backToCurrent(): void {
    viewVersion(null);
    show(documentText(schema.working));
}

export const initJsonTab = (): void => area().addEventListener('input', () => setTyped(isTyped()));

export function renderJsonTab(): void {
    const { tab, viewing, working, loaded } = schema;
    for (const [name, panel, button] of [['builder', 'schema-builder', 'schema-tab-builder'], ['json', 'schema-json-view', 'schema-tab-json']]) {
        requireId(panel).hidden = name !== tab;
        requireId(button).classList.toggle('is-active', name === tab);
        requireId(button).setAttribute('aria-selected', String(name === tab));
    }
    area().readOnly = viewing !== null || !loaded;
    const banner = requireId('schema-version-banner');
    banner.hidden = viewing === null;
    banner.replaceChildren(...(viewing === null ? [] : [
        h('span', {}, `Viewing version ${viewing} (read-only).`),
        h('button', { type: 'button', class: 'vf-btn vf-btn--sm', onclick: backToCurrent }, 'Back to the current schema'),
    ]));
    // The document changed under the tab: what is being typed stays.
    if (tab === 'json' && viewing === null && held !== working && !schema.typed) show(documentText(working));
}
