/**
 * The schema being edited on the settings page: what the server has, what is
 * in hand, and what is shown of it. Everything reads `schema`; only the
 * functions here change it, and `onSchemaChange` hears of it.
 */
import type { Media, PredictionRunOut, ProjectSchemaDocument, SchemaVersionOut } from '../../core/types.js';
import { cleanDocument, clone, sameDocument } from './document.js';
import { documentRule, merge, renameClass, type Answers, type Merged } from './merge.js';

export interface ProjectSchemaOptions {
    project: string;
    media: Media;
    writer: boolean;
    /** Called after a save to refresh the tasks / classes cards. */
    onSaved?: () => void;
}

export type SchemaTab = 'builder' | 'json';

const empty = (): ProjectSchemaDocument => ({ tasks: [], fields: [], columns: [] });

interface SchemaState {
    options: ProjectSchemaOptions;
    /** Whether the documents below are the project's, not empty ones before them. */
    loaded: boolean;
    /** What `working`, or the text being typed, was made from. */
    saved: ProjectSchemaDocument;
    /** What the server had when it was last asked: `saved`, unless both changed something and it is still to be asked. */
    latest: ProjectSchemaDocument;
    working: ProjectSchemaDocument;
    versions: SchemaVersionOut[];
    /** The old version the JSON tab shows, read-only. */
    viewing: number | null;
    tab: SchemaTab;
    /** Whether the JSON tab holds something typed that is not in `working` yet. */
    typed: boolean;
    saving: boolean;
    /** Model runs, for the optional run filter of a prediction column. */
    runs: PredictionRunOut[];
    /** What to say of the runs while they are not there: that they load, or could not be read. */
    runsNote: string;
}

const state: SchemaState = {
    options: { project: '', media: 'image', writer: false },
    loaded: false, saved: empty(), latest: empty(), working: empty(), versions: [], viewing: null,
    tab: 'builder', typed: false, saving: false, runs: [], runsNote: ' The runs are still loading; open this again in a moment.',
};
export const schema: Readonly<SchemaState> = state;

const listeners: Array<() => void> = [];
/** Hear of every change to what is shown. */
export const onSchemaChange = (listener: () => void): void => { listeners.push(listener); };
const changed = (): void => listeners.forEach((listener) => listener());

export function configure(options: ProjectSchemaOptions): void {
    state.options = options;
    changed();
}

/** Whether something is not saved. */
export const isEdited = (): boolean => state.typed || !sameDocument(state.working, state.saved);

/** Whether leaving the page would lose something. */
export const hasUnsavedSchema = (): boolean => state.loaded && isEdited();

/** Whether the document can be changed: by someone who may, and not an old version. */
export const isEditable = (): boolean => state.options.writer && state.loaded && state.viewing === null;

/** Change the document in hand. */
export function edit(change: (doc: ProjectSchemaDocument) => void): void {
    change(state.working);
    changed();
}

/** Whether what is in hand was made from an older version than the server has. */
export const isBehind = (): boolean => state.saved !== state.latest;

/**
 * Put what is in hand on top of what the server has. What is still to be asked or
 * told before that is the answer, and then all stays as it was; null when it is done.
 */
export function catchUp(answers?: Answers): Merged<ProjectSchemaDocument> | null {
    const merged = merge(documentRule, cleanDocument(state.saved), cleanDocument(state.working), cleanDocument(state.latest), answers);
    if (merged.asked.length || merged.lost.length) return merged;
    state.working = merged.value;
    state.saved = state.latest;
    changed();
    return null;
}

/** The classes renamed since the text being typed was first changed. */
let renames: Array<(doc: ProjectSchemaDocument) => void> = [];

/** Put another document in hand: a file's, another project's, or the one typed as JSON. */
export function replaceDocument(doc: ProjectSchemaDocument): void {
    if (state.typed) renames.forEach((rename) => rename(doc));
    renames = [];
    state.working = doc;
    state.typed = false;
    if (isBehind()) catchUp();
    changed();
}

/**
 * The server's document has come: read, or saved here as it was in `from`. What was
 * changed since `from` stays in hand, on top of it. Text being typed stays the text of
 * the version it was typed on, until it is saved.
 */
export function takeDocument(fresh: ProjectSchemaDocument, from: ProjectSchemaDocument = state.saved): void {
    Object.assign(state, { saved: from, latest: clone(fresh), loaded: true });
    if (!state.typed) catchUp();
    changed();
}

/** A class was renamed here, on another card: what is in hand of it goes by the new name. */
export function renameInHand(taskKey: string | undefined, from: string, to: string): void {
    const rename = (doc: ProjectSchemaDocument): void => renameClass(doc, taskKey, from, to);
    [state.saved, state.working].forEach(rename);
    // Text being typed still has the old name: it gets the new one once it is taken in hand.
    if (state.typed) renames.push(rename);
}

export function takeVersions(versions: SchemaVersionOut[]): void {
    state.versions = versions;
    changed();
}

export function takeRuns(runs: PredictionRunOut[]): void {
    state.runs = runs;
    state.runsNote = '';
}

export function missRuns(): void {
    state.runsNote = ' The runs could not be loaded; reload the page to pick one.';
}

export function setTyped(typed: boolean): void {
    state.typed = typed;
    if (!typed) renames = [];
    changed();
}

export function setSaving(saving: boolean): void {
    state.saving = saving;
    changed();
}

export function showTab(tab: SchemaTab): void {
    state.tab = tab;
    changed();
}

/** Show an old version in the JSON tab, or with null the document in hand again. */
export function viewVersion(version: number | null): void {
    state.viewing = version;
    changed();
}
