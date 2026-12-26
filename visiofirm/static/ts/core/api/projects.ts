/** Projects: their tasks, schema, templates and guide, and what imports and exports them. */
import type {
    AskedChange, AttributeDef, ClassBalance, ClassSchema, ExportContents, Guide, ImportResult, ProjectDetail,
    ProjectSchemaDocument, ProjectStatistics, ProjectSummary, ProjectTask, SchemaApplyResult, SchemaUpdate,
    SchemaVersionOut, Skeleton, TaskCreate, TaskUpdate, TemplateCreate, TemplateInfo,
} from '../types.js';
import { ANSWER_MS, request, send } from '../http.js';
import { project, segment } from './paths.js';

/** A class's schema, and the `etag` that tells whether the project's changed since. */
interface StoredClass { schema: ClassSchema; etag: string | null }
const storedClass = async (answer: Response): Promise<StoredClass> =>
    ({ schema: (await answer.json()) as ClassSchema, etag: answer.headers.get('ETag') });

export const tasks = {
    list: (name: string, archived = false) =>
        request<ProjectTask[]>('GET', `${project(name)}/tasks`, { query: { archived } }),
    add: (name: string, body: TaskCreate) =>
        request<ProjectTask>('POST', `${project(name)}/tasks`, { json: body }),
    update: (name: string, key: string, body: TaskUpdate) =>
        request<ProjectTask>('PATCH', `${project(name)}/tasks/${segment(key)}`, { json: body }),
    /** Delete an empty task; one holding annotations is archived when ``archive``, refused otherwise. */
    remove: (name: string, key: string, archive = false) =>
        request<ProjectTask | null>('DELETE', `${project(name)}/tasks/${segment(key)}`,
                                    { query: { archive } }),
};

export const projects = {
    list: () => request<ProjectSummary[]>('GET', '/projects'),
    suggestName: () => request<{ name: string }>('GET', '/projects/suggest-name'),
    create: (body: Record<string, unknown>) => request<ProjectDetail>('POST', '/projects', { json: body }),
    statistics: (name: string) => request<ProjectStatistics>('GET', `${project(name)}/statistics`),
    classBalance: (name: string) => request<ClassBalance>('GET', `${project(name)}/class-balance`),
    classes: (name: string) => request<string[]>('GET', `${project(name)}/classes`),
    addClasses: (name: string, classes: string[]) =>
        request<{ added: number; classes: string[] }>('POST', `${project(name)}/classes`, { json: { classes } }),
    /** Where the class list is locked: ask whoever decides for a change of it. */
    askForClasses: (name: string, change: AskedChange) =>
        request<{ id: number | string; decided_by: string }>('POST', `${project(name)}/classes/requests`, { json: change }),
    importUpload: (name: string, body: { upload_id: string; target_fps?: number }) =>
        request<ImportResult>('POST', `${project(name)}/imports`, { json: body }),
    exportDataset: (name: string, body: Record<string, unknown>, signal?: AbortSignal) =>
        send('POST', `${project(name)}/exports`, { json: body, signal }),
    /** What such an export would hold; nothing is built. */
    exportContents: (name: string, body: { format: string | null; images?: string[]; unannotated: boolean }) =>
        request<ExportContents>('POST', `${project(name)}/exports/contents`, { json: body }),
    classSchema: async (name: string, className: string, task?: string | null): Promise<StoredClass> =>
        storedClass(await send('GET', `${project(name)}/classes/${segment(className)}/schema`, { query: { task: task ?? undefined } })),
    setClassSchema: async (
        name: string, className: string,
        body: { attributes?: AttributeDef[]; skeleton?: Skeleton | string | null },
        task?: string | null, ifMatch?: string | null,
    ): Promise<StoredClass> => storedClass(await send('PUT',
        `${project(name)}/classes/${segment(className)}/schema`,
        { query: { task: task ?? undefined }, json: body, headers: ifMatch ? { 'If-Match': ifMatch } : {} })),
};

/** The labelling guide, and whether the signed-in person has read this version of it. */
export const guide = {
    get: (name: string) => request<Guide>('GET', `${project(name)}/guide`),
    acknowledge: (name: string, version: number) =>
        request<Guide>('POST', `${project(name)}/guide/ack`, { json: { version } }),
};

/** The project.json document: tasks, item fields, columns and versions. */
export const schema = {
    get: (name: string, version?: number) =>
        request<ProjectSchemaDocument>('GET', `${project(name)}/schema`, { query: { version }, limit: ANSWER_MS }),
    /** `ifVersion` refuses the change (412) if the schema is at another version by now. */
    update: (name: string, body: SchemaUpdate, ifVersion?: number) =>
        request<SchemaApplyResult>('PUT', `${project(name)}/schema`,
                                   { json: body, headers: ifVersion ? { 'If-Match': `"${ifVersion}"` } : {} }),
    versions: (name: string) => request<SchemaVersionOut[]>('GET', `${project(name)}/schema/versions`),
};

/** The template gallery: built-in and saved project.json templates. */
export const templates = {
    list: () => request<TemplateInfo[]>('GET', '/templates'),
    create: (body: TemplateCreate) => request<TemplateInfo>('POST', '/templates', { json: body }),
};
