/** The project.json document of the settings page: read from text, and cleaned to compare or save. */
import { isRecord } from '../../core/json.js';
import { same } from './merge.js';
import type { AttributeDef, ClassDoc, ClassSchema, ColumnDoc, ProjectSchemaDocument, Skeleton, TaskDoc } from '../../core/types.js';

export const MAX_COLUMNS = 10;

export const CHANGED_MEANWHILE = 'Somebody else changed this meanwhile. Your changes and theirs are together now: look it over, then save again.';

export const clone = <T>(value: T): T => structuredClone(value);

/** A field without its empty settings: left out and null mean the same. */
function cleanField(defn: AttributeDef): AttributeDef {
    const set = Object.entries(defn).filter(([, value]) => value !== null && value !== undefined);
    return { ...Object.fromEntries(set), key: defn.key, type: defn.type };
}

/** The document as a person writes it: without its version, without places, which follow from the order, and without settings that say nothing. */
export function cleanDocument(doc: ProjectSchemaDocument): ProjectSchemaDocument {
    const out = clone(doc);
    delete out.version;
    for (const placed of [...out.tasks, ...out.columns]) delete placed.position;
    out.fields = out.fields.map(cleanField);
    for (const cls of out.tasks.flatMap((task) => task.classes)) cls.attributes = cls.attributes.map(cleanField);
    return out;
}

/** The document as the JSON tab shows it and a file holds it. */
export const documentText = (doc: ProjectSchemaDocument): string => JSON.stringify(cleanDocument(doc), null, 2);

export const sameDocument = (a: ProjectSchemaDocument, b: ProjectSchemaDocument): boolean => same(cleanDocument(a), cleanDocument(b));

/** A task's classes by name, as the editor has them. */
export const schemasOf = (task: TaskDoc): Record<string, ClassSchema> => Object.fromEntries(task.classes.map((cls) =>
    [cls.name, { name: cls.name, attributes: cls.attributes, skeleton: cls.skeleton ?? null, hotkey: cls.hotkey }]));

/** The key a column gets from its name. */
export function keyFromName(name: string): string {
    return name.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
        .replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 64) || 'column';
}

// ---------------------------------------------------------------- reading one
// What the page itself needs of a document; the server checks the rest.

/** What was typed or sent for `T`, whose `Parts` are still to be looked at. */
type Unread<T, Parts extends keyof T> = Omit<T, Parts> & { [part in Parts]?: unknown };

const isField = (value: unknown): value is Unread<AttributeDef, 'options'> =>
    isRecord(value) && typeof value.key === 'string' && typeof value.type === 'string';
const isClass = (value: unknown): value is Unread<ClassDoc, 'attributes'> => isRecord(value) && typeof value.name === 'string';
const isTask = (value: unknown): value is Unread<TaskDoc, 'classes'> =>
    isRecord(value) && typeof value.key === 'string' && typeof value.type === 'string';
const isColumn = (value: unknown): value is Unread<ColumnDoc, 'source'> =>
    isRecord(value) && typeof value.key === 'string' && typeof value.name === 'string';
const isSource = (value: unknown): value is ColumnDoc['source'] => isRecord(value) && typeof value.type === 'string';
const isWeights = (value: unknown): value is Record<string, number> => isRecord(value);
const isDocument = (value: unknown): value is Unread<ProjectSchemaDocument, 'tasks' | 'fields' | 'columns' | 'field_weights'> => isRecord(value);

function list(value: unknown, otherwise: string): unknown[] {
    if (!Array.isArray(value)) throw new Error(otherwise);
    return value;
}

function readField(value: unknown, unnamed: string, what: string): AttributeDef {
    if (!isField(value)) throw new Error(unnamed);
    const { options, ...rest } = value;
    if (options === undefined) return rest;
    return { ...value, options: list(options, `${what.replace('*', value.key)} options must be a list`).map(String) };
}

function readClass(value: unknown, task: string, index: number): ClassDoc {
    // As in a file written by hand: its name alone.
    if (typeof value === 'string') return { name: value, attributes: [] };
    if (!isClass(value)) throw new Error(`Task "${task}" class ${index + 1} needs a name`);
    const attributes = list(value.attributes ?? [], `Class "${value.name}" attributes must be a list`);
    return {
        ...value,
        attributes: attributes.map((attribute) => readField(attribute,
            `Every attribute of "${value.name}" needs a key and a type`, `Attribute "*" of "${value.name}"`)),
    };
}

function readTask(value: unknown, index: number): TaskDoc {
    if (!isTask(value)) throw new Error(`Task ${index + 1} needs a key and a type`);
    const classes = list(value.classes ?? [], `Task "${value.key}" classes must be a list`);
    return { ...value, classes: classes.map((cls, at) => readClass(cls, value.key, at)) };
}

function readColumn(value: unknown): ColumnDoc {
    if (!isColumn(value)) throw new Error('Every column needs a key and a name');
    const { source } = value;
    if (!isSource(source)) throw new Error(`Column "${value.key}" needs a source with a type`);
    return { ...value, source };
}

/** The document of a project.json; throws what is wrong with it. */
export function readDocument(text: string): ProjectSchemaDocument {
    const raw: unknown = JSON.parse(text);
    if (!isDocument(raw)) throw new Error('project.json must be an object');
    const tasks = list(raw.tasks, 'project.json needs a tasks list');
    const fields = list(raw.fields, 'project.json needs a fields list');
    const columns = list(raw.columns ?? [], 'columns must be a list');
    const weights = raw.field_weights ?? {};
    if (!isWeights(weights)) throw new Error('field_weights must be an object of field key to weight');
    const out: ProjectSchemaDocument = {
        ...raw,
        fields: fields.map((field) => readField(field, 'Every item field needs a key and a type', 'Field "*"')),
        columns: columns.map(readColumn),
        tasks: tasks.map(readTask),
        field_weights: weights,
    };
    delete out.version;
    return out;
}

/** The skeleton of a class's keypoints; throws what is wrong with it. */
export function readSkeleton(text: string): Skeleton {
    let raw: unknown;
    try {
        raw = JSON.parse(text);
    } catch {
        throw new Error('Skeleton JSON is not valid JSON');
    }
    const isSkeleton = (value: unknown): value is Unread<Skeleton, 'edges' | 'flip'> => isRecord(value) && typeof value.name === 'string'
        && Array.isArray(value.points) && value.points.every((point) => isRecord(point) && typeof point.name === 'string');
    const isPairs = (value: unknown): value is Array<[number, number]> => Array.isArray(value)
        && value.every((pair) => Array.isArray(pair) && pair.length === 2 && pair.every((end) => typeof end === 'number'));
    if (!isSkeleton(raw)) throw new Error('A skeleton needs a name and a list of points, each with a name');
    const { edges = [], flip = [] } = raw;
    if (!isPairs(edges) || !isPairs(flip)) throw new Error('The edges and the flip pairs are lists of two point numbers');
    return { ...raw, edges, flip };
}
