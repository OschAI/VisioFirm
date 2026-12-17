import type {
    Guide, ImageHistory,
    Account, Annotation, AnnotationFileSummary, ImageComment, AnnotationSet, AnnotationSets, Comparison, CompareObject, Mask, AnnotationPage, DeviceInfo, FrameSummary,
    Box3D, Camera, DepthInfo, DepthModel, ImageCounts, ImagePage, ImageQuery, ImportResult, Invitation, InvitationCreated, JobStatus, Member,
    ModelCatalog, OcrRegionIn, OcrResult, ReadingOrderResult,
    Organisation, ProjectDetail, ProjectTask, SceneInfo, SceneUp, TaskCreate, TaskUpdate, UpAxis,
    AnnotationTypeInfo, AttributeDef, ClassSchema, Skeleton, TextSearch,
    ClassBalance, FrameAttributeRange, GridView, ProjectStatistics, ProjectSummary, Role, BatchStored, TrackingOptions, TrackAttributeResult, TrackRequest, VideoSummary, VideoTrack, WireAnnotation,
    AssignmentResult, ImageTask, IssueCategory, NextTask, QueueKind, QueueState, ReviewFlag,
    ProjectSchemaDocument, SchemaApplyResult, SchemaUpdate, SchemaVersionOut, ProjectColumnOut, ColumnCreate,
    TemplateInfo, TemplateCreate, ItemResponseOut, ItemResponseSave, ResponseValidation,
    PredictionRunOut, EvaluationOut, EvaluationRequest, UncertaintyOut,
    BulkRequest, ProjectAnalytics, TimeRecorded,
} from './types.js';
import { ApiError, recordRequest, reportFailedRequest } from './errorReporter.js';

export { ApiError } from './errorReporter.js';

/**
 * The only module that talks to the server.
 *
 * Everything goes through `/api/v1`, so the wire format is described once
 * rather than re-derived at every call site. It is also where the two
 * annotation shapes meet: the server speaks bboxes and flat polygon rings, the
 * canvas works in discrete coordinates because that is what hit-testing and
 * dragging need.
 */

const BASE = '/api/v1';

export interface SegmentResult {
    polygon: Array<[number, number]>;
    x: number;
    y: number;
    width: number;
    height: number;
    score: number;
    backend: string;
    box3d: Box3D | null;
    /** The object's pixels, when the request asked for them. */
    mask: Mask | null;
}

export type QueryValue = string | number | boolean | undefined | null | readonly string[];

export interface RequestOptions {
    json?: unknown;
    form?: FormData;
    query?: Record<string, QueryValue>;
    signal?: AbortSignal;
    headers?: Record<string, string>;
    /** The request still leaves when the page is going away. */
    keepalive?: boolean;
    /** What ``path`` is under; the sign-in routes sit outside the API. */
    root?: string;
}

/** The body of every error the API answers. */
interface ErrorEnvelope {
    error?: string;
    detail?: string;
    context?: Record<string, unknown>;
    incident?: string;
    request_id?: string;
}

/** How often a busy server is asked again before its answer is shown. */
const BUSY_RETRIES = 3;

/**
 * Ask again when the server says it is busy and for how long (a 503 with
 * Retry-After, as when another change holds the database). A POST is left to
 * its caller: part of it may have been done.
 */
async function patiently(ask: () => Promise<Response>, method: string): Promise<Response> {
    for (let attempt = 0; ; attempt++) {
        const response = await ask();
        const wait = Number(response.headers.get('Retry-After') ?? NaN);
        if (response.status !== 503 || method === 'POST' || attempt === BUSY_RETRIES || !(wait <= 30)) return response;
        await new Promise((resolve) => window.setTimeout(resolve, wait * 1000));
    }
}

/** Raise the server's message rather than a bare status code, as an {@link ApiError}. */
async function send(method: string, path: string, options: RequestOptions = {}): Promise<Response> {
    const url = new URL((options.root ?? BASE) + path, window.location.origin);
    for (const [key, value] of Object.entries(options.query ?? {})) {
        if (value === undefined || value === null) continue;
        if (Array.isArray(value)) {
            for (const part of value) url.searchParams.append(key, String(part));
        } else {
            url.searchParams.set(key, String(value));
        }
    }

    const init: RequestInit = { method, headers: { ...options.headers }, signal: options.signal, keepalive: options.keepalive };
    if (options.json !== undefined) {
        init.headers = { ...init.headers, 'Content-Type': 'application/json' };
        init.body = JSON.stringify(options.json);
    } else if (options.form !== undefined) {
        init.body = options.form;
    }

    const response = await patiently(() => {
        const started = performance.now();
        return fetch(url, init).then((answer) => {
            recordRequest(method, url.pathname, answer.status, performance.now() - started);
            return answer;
        });
    }, method);
    if (response.ok) return response;

    let body: ErrorEnvelope = {};
    try {
        body = (await response.json()) as ErrorEnvelope;
    } catch {
        // A non-JSON error body (a proxy's page) still leaves the status text worth reporting.
    }
    const error = new ApiError(
        body.detail || response.statusText, response.status, body.error ?? null,
        body.request_id ?? response.headers.get('X-Request-ID'), body.incident ?? null, body.context ?? {},
    );
    if (response.status >= 500) reportFailedRequest(error, method, url.pathname);
    throw error;
}

export async function request<T>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
    const response = await send(method, path, options);
    return response.status === 204 ? (null as T) : (response.json() as Promise<T>);
}

// ---------------------------------------------------------------- annotations

/** Task id to key: the server answers with ids, and is told keys. */
const taskKeys = new Map<number, string>();

/** The editor's tasks, so its annotations can be read and written by task key. */
export function rememberTasks(tasks: readonly ProjectTask[]): void {
    taskKeys.clear();
    for (const task of tasks) taskKeys.set(task.id, task.key);
}

function fromServer(annotation: WireAnnotation, isPrediction = false): Annotation {
    const out: Annotation = {
        id: annotation.id,
        image_id: annotation.image_id,
        type: annotation.type,
        label: annotation.label,
        rotation: annotation.rotation || 0,
        isPreannotation: isPrediction,
    };
    if (isPrediction && annotation.confidence !== null) out.confidence = annotation.confidence;
    if (isPrediction && annotation.origin) out.origin = annotation.origin;
    if (annotation.run_id) out.run_id = annotation.run_id;
    const task = annotation.task_id === null ? undefined : taskKeys.get(annotation.task_id);
    if (task) out.task = task;

    if (annotation.bbox) {
        const [x, y, width, height] = annotation.bbox;
        Object.assign(out, { x, y, width, height });
    }
    if (annotation.box3d) out.box3d = annotation.box3d;
    if (annotation.attributes) out.attributes = { ...annotation.attributes };
    if (annotation.track_id != null) out.track_id = annotation.track_id;
    if (annotation.keypoints?.length) {
        out.keypoints = annotation.keypoints.map(
            ([x, y, v]) => [x, y, (v === 1 || v === 0 ? v : 2)] as [number, number, 0 | 1 | 2]);
    } else if (annotation.type === 'keypoints' && annotation.geometry?.points) {
        out.keypoints = (annotation.geometry.points as number[][]).map(
            ([x, y, v]) => [x, y, (v === 1 || v === 0 ? v : 2)] as [number, number, 0 | 1 | 2]);
    }
    if (annotation.geometry) out.geometry = { ...annotation.geometry };
    if (annotation.type === 'polyline' && annotation.geometry?.points) {
        out.points = (annotation.geometry.points as number[][]).map(([x, y]) => ({ x, y }));
        out.closed = false;
    }
    if (annotation.type === 'point' && annotation.geometry) {
        out.points = [{ x: Number(annotation.geometry.x), y: Number(annotation.geometry.y) }];
    }
    if (annotation.mask) out.mask = annotation.mask;
    if (annotation.segmentation?.length) {
        const flat = annotation.segmentation[0];
        out.points = [];
        for (let i = 0; i + 1 < flat.length; i += 2) out.points.push({ x: flat[i], y: flat[i + 1] });
        out.closed = true;
    }
    if (annotation.text != null) out.text = annotation.text;
    if (annotation.reading_order != null) out.readingOrder = annotation.reading_order;
    if (annotation.text_meta) out.textMeta = annotation.text_meta;
    if (!isPrediction && annotation.confidence !== null) out.confidence = annotation.confidence;
    return out;
}

export function toServer(annotation: Annotation): Record<string, unknown> {
    const out: Record<string, unknown> = {
        label: annotation.label,
        type: annotation.type,
        rotation: annotation.rotation || 0,
    };
    // A 3D box is the whole geometry, and the server's 3D path rejects an
    // annotation without one -- so it is written before anything else.
    if (annotation.box3d) out.box3d = annotation.box3d;
    if (annotation.mask) out.mask = annotation.mask;
    if (annotation.attributes !== undefined) out.attributes = annotation.attributes;
    if (annotation.keypoints) out.keypoints = annotation.keypoints.map(([x, y, v]) => [x, y, v]);
    if (annotation.geometry && !['keypoints', 'polyline', 'point'].includes(annotation.type)) {
        out.geometry = annotation.geometry;
    }
    // The editor moves x/y/width/height and points; those are the geometry.
    if (annotation.type === 'keypoints') {
        // sent above as keypoints; the box is derived server-side
    } else if (annotation.points?.length) out.points = annotation.points;
    else if (Number.isFinite(annotation.width)) {
        out.bbox = [annotation.x, annotation.y, annotation.width, annotation.height];
    }
    if (annotation.isPreannotation) {
        out.confidence = annotation.confidence ?? annotation.textMeta?.confidence ?? 1;
        if (annotation.origin) out.origin = annotation.origin;
    }
    if (annotation.text !== undefined) out.text = annotation.text;
    if (annotation.readingOrder !== undefined) out.reading_order = annotation.readingOrder;
    if (annotation.textMeta) {
        // Keep a prediction's confidence in text_meta too, so acceptance does not lose it.
        const meta = annotation.isPreannotation && annotation.confidence !== undefined
            ? { ...annotation.textMeta, confidence: annotation.textMeta.confidence ?? annotation.confidence }
            : annotation.textMeta;
        out.text_meta = meta;
    }
    if (annotation.task) out.task = annotation.task;
    if (annotation.track_id != null) out.track_id = annotation.track_id;
    if (annotation.run_id) out.run_id = annotation.run_id;
    return out;
}

const project = (name: string): string => `/projects/${encodeURIComponent(name)}`;
const org = (slug: string): string => `/orgs/${encodeURIComponent(slug)}`;

/** Query parameters for the image listing: custom columns, sort and filters. */
function filterParams(query: ImageQuery): string[] | undefined {
    const values = [...(query.filters ?? []), ...(query.filter ? [JSON.stringify(query.filter)] : [])];
    return values.length ? values : undefined;
}

function imageQuery(query: ImageQuery & { limit?: number; after?: string; offset?: number }): Record<string, QueryValue> {
    const { filters, filter, columns, ...rest } = query;
    const combined = filterParams({ filters, filter, order: query.order });
    return {
        ...rest,
        ...(columns !== undefined ? { columns: columns.join(',') } : {}),
        ...(combined ? { filter: combined } : {}),
    };
}

/** Query parameters for the endpoints that count or position images under the same filters. */
function filterQuery(query: ImageQuery): Record<string, QueryValue> {
    const combined = filterParams(query);
    return {
        status: query.status,
        queue: query.queue,
        search: query.search,
        text: query.text,
        stage: query.stage,
        split: query.split,
        ...(combined ? { filter: combined } : {}),
    };
}

// --------------------------------------------------------------------- server

export const api = {
    devices: () => request<DeviceInfo>('GET', '/devices'),
    models: () => request<ModelCatalog>('GET', '/models'),
    /** What a task can be: the registry's annotation types. */
    annotationTypes: () => request<AnnotationTypeInfo[]>('GET', '/annotation-types'),

    tasks: {
        list: (name: string, archived = false) =>
            request<ProjectTask[]>('GET', `${project(name)}/tasks`, { query: { archived } }),
        add: (name: string, body: TaskCreate) =>
            request<ProjectTask>('POST', `${project(name)}/tasks`, { json: body }),
        update: (name: string, key: string, body: TaskUpdate) =>
            request<ProjectTask>('PATCH', `${project(name)}/tasks/${encodeURIComponent(key)}`, { json: body }),
        /** Delete an empty task; one holding annotations is archived when ``archive``, refused otherwise. */
        remove: (name: string, key: string, archive = false) =>
            request<ProjectTask | null>('DELETE', `${project(name)}/tasks/${encodeURIComponent(key)}`,
                                        { query: { archive } }),
    },
    me: () => request<Account>('GET', '/me'),

    orgs: {
        list: () => request<Organisation[]>('GET', '/orgs'),
        create: (name: string) => request<Organisation>('POST', '/orgs', { json: { name } }),
        members: (slug: string) => request<Member[]>('GET', `${org(slug)}/members`),
        setMember: (slug: string, username: string, role: Role) =>
            request<Member>('PUT', `${org(slug)}/members`, { json: { username, role } }),
        removeMember: (slug: string, username: string) =>
            request<null>('DELETE', `${org(slug)}/members/${encodeURIComponent(username)}`),
        invitations: (slug: string) => request<Invitation[]>('GET', `${org(slug)}/invitations`),
        invite: (slug: string, email: string | null, role: Role, expiresInDays: number) =>
            request<InvitationCreated>('POST', `${org(slug)}/invitations`, {
                json: { email, role, expires_in_days: expiresInDays },
            }),
        cancelInvitation: (slug: string, id: number) => request<null>('DELETE', `${org(slug)}/invitations/${id}`),
        setLogo(slug: string, file: File) {
            const form = new FormData();
            form.append('file', file);
            return request<Organisation>('PUT', `${org(slug)}/logo`, { form });
        },
        removeLogo: (slug: string) => request<Organisation>('DELETE', `${org(slug)}/logo`),
    },

    uploads: {
        create: () => request<{ upload_id: string }>('POST', '/uploads'),
        /** Several whole files in one request; each is accepted or rejected on its own. */
        batch(uploadId: string, files: readonly File[], signal?: AbortSignal) {
            const form = new FormData();
            for (const file of files) form.append('files', file, file.name);
            return request<BatchStored>('POST', `/uploads/${uploadId}/batch`, { form, signal });
        },
        putChunk(uploadId: string, part: { fileId: string; chunkIndex: number; blob: Blob; filename: string },
                 signal?: AbortSignal) {
            const form = new FormData();
            form.append('file_id', part.fileId);
            form.append('chunk_index', String(part.chunkIndex));
            form.append('chunk', part.blob, part.filename);
            return request<unknown>('PUT', `/uploads/${uploadId}/chunks`, { form, signal });
        },
        assemble(uploadId: string, file: { fileId: string; filename: string; totalChunks: number },
                 signal?: AbortSignal) {
            const form = new FormData();
            form.append('file_id', file.fileId);
            form.append('filename', file.filename);
            form.append('total_chunks', String(file.totalChunks));
            return request<{ filename: string; size: number }>('POST', `/uploads/${uploadId}/files`,
                                                                { form, signal });
        },
        inspectAnnotations: (uploadId: string, classes: string) =>
            request<AnnotationFileSummary>('GET', `/uploads/${uploadId}/annotations`, { query: { classes } }),
        discard: (uploadId: string) => request<null>('DELETE', `/uploads/${uploadId}`),
    },

    projects: {
        list: () => request<ProjectSummary[]>('GET', '/projects'),
        suggestName: () => request<{ name: string }>('GET', '/projects/suggest-name'),
        searchText: (name: string, q: string, { limit = 200, task = null }: { limit?: number; task?: string | null } = {}) =>
            request<TextSearch>('GET', `${project(name)}/text`, { query: { q, limit, task } }),
        create: (body: Record<string, unknown>) => request<ProjectDetail>('POST', '/projects', { json: body }),
        statistics: (name: string) => request<ProjectStatistics>('GET', `${project(name)}/statistics`),
        classBalance: (name: string) => request<ClassBalance>('GET', `${project(name)}/class-balance`),
        classes: (name: string) => request<string[]>('GET', `${project(name)}/classes`),
        addClasses: (name: string, classes: string[]) =>
            request<{ added: number; classes: string[] }>('POST', `${project(name)}/classes`, { json: { classes } }),
        importUpload: (name: string, body: { upload_id: string; target_fps?: number }) =>
            request<ImportResult>('POST', `${project(name)}/imports`, { json: body }),
        exportDataset: (name: string, body: Record<string, unknown>, signal?: AbortSignal) =>
            send('POST', `${project(name)}/exports`, { json: body, signal }),
        classSchema: (name: string, className: string, task?: string | null) =>
            request<ClassSchema>('GET',
                `${project(name)}/classes/${encodeURIComponent(className)}/schema`,
                { query: { task: task ?? undefined } }),
        setClassSchema: (
            name: string, className: string,
            body: { attributes?: AttributeDef[]; skeleton?: Skeleton | string | null },
            task?: string | null,
        ) => request<ClassSchema>('PUT',
            `${project(name)}/classes/${encodeURIComponent(className)}/schema`,
            { query: { task: task ?? undefined }, json: body }),
    },

    images: {
        /** Every save of an image, of its final annotation and of each person's own, newest first. */
        history: (name: string, filename: string) =>
            request<ImageHistory>('GET', `${project(name)}/images/${encodeURIComponent(filename)}/history`),
        /** One bounded page: `after` (the previous page's cursor) to walk on, `offset` to jump. */
        page: (name: string, query: ImageQuery & { limit: number; after?: string; offset?: number }) =>
            request<ImagePage>('GET', `${project(name)}/images/page`, { query: imageQuery(query) }),
        counts: (name: string, query: ImageQuery) =>
            request<ImageCounts>('GET', `${project(name)}/images/counts`, { query: filterQuery(query) }),
        position: (name: string, filename: string, query: ImageQuery) =>
            request<{ index: number | null }>('GET', `${project(name)}/images/position`,
                                              { query: { ...filterQuery(query), order: query.sort ?? query.order, filename } }),
        remove: (name: string, images: string[]) =>
            request<{ deleted: number }>('DELETE', `${project(name)}/images`, { json: { images } }),
        gridView: (name: string) => request<GridView>('GET', `${project(name)}/grid-view`),
        saveGridView: (name: string, view: GridView) =>
            request<GridView>('PUT', `${project(name)}/grid-view`, { json: view }),
        archive: (name: string, images: string[], signal?: AbortSignal) =>
            send('POST', `${project(name)}/images/archive`, { json: { images }, signal }),
        /** Bulk action on selected images or all matching a filter tree; returns the job. */
        bulk: (name: string, body: BulkRequest) =>
            request<JobStatus>('POST', `${project(name)}/images/bulk`, { json: body }),
        /** Report active seconds for one image visit; keepalive sends it as the page closes. */
        logTime: async (name: string, filename: string, seconds: number, keepalive = false): Promise<void> => {
            const path = `${project(name)}/images/${encodeURIComponent(filename)}/time`;
            if (keepalive) {
                await send('POST', path, { json: { seconds }, keepalive });
                return;
            }
            await request<TimeRecorded>('POST', path, { json: { seconds } });
        },
        analytics: (name: string, query: { from?: string; to?: string; days?: number; tz?: string } = {}) =>
            request<ProjectAnalytics>('GET', `${project(name)}/analytics`, { query }),
        analyticsCsv: (name: string, query: { from?: string; to?: string; days?: number; tz?: string } = {}) =>
            send('GET', `${project(name)}/analytics`, { query: { ...query, format: 'csv' } }),
        /** Download a kept export the bulk export job prepared. */
        downloadExport: (url: string) => send('GET', url, { root: '' }),
        async annotations(name: string, filename: string): Promise<AnnotationPage> {
            const body = await request<{
                annotations: WireAnnotation[]; predictions: WireAnnotation[]; reviewed: boolean; etag: string | null;
            }>('GET', `${project(name)}/images/${encodeURIComponent(filename)}/annotations`);
            return {
                annotations: body.annotations.map((a) => fromServer(a, false)),
                preannotations: body.predictions.map((a) => fromServer(a, true)),
                reviewed: body.reviewed,
                etag: body.etag,
            };
        },
        /**
         * Replace an image's annotations. A plain save is an approval: every
         * item becomes the annotator's. `draft` keeps work in progress
         * instead -- proposals stay proposals and the image stays unreviewed.
         * `ifMatch` refuses the write (412) if the image changed since that ETag.
         */
        saveAnnotations: (name: string, filename: string, annotations: Annotation[],
                          { draft = false, ifMatch = null }: { draft?: boolean; ifMatch?: string | null } = {}) =>
            request<{ saved: number; etag: string | null }>(
                'PUT', `${project(name)}/images/${encodeURIComponent(filename)}/annotations`,
                { json: { annotations: annotations.map(toServer), draft }, headers: ifMatch ? { 'If-Match': ifMatch } : {} },
            ),
        /** OCR one image or one region of it now; nothing is stored. */
        ocr: (name: string, filename: string, body: {
            region?: OcrRegionIn | null; engine?: string; languages?: string[] | null;
            granularity?: string; task?: string | null;
        }) => request<OcrResult>('POST', `${project(name)}/images/${encodeURIComponent(filename)}/ocr`, { json: body }),
        /** Number the image's text regions 1..n in this order. */
        readingOrder: (name: string, filename: string, annotationIds: number[], task?: string | null) =>
            request<ReadingOrderResult>(
                'POST', `${project(name)}/images/${encodeURIComponent(filename)}/reading-order`,
                { json: { annotation_ids: annotationIds, ...(task ? { task } : {}) } },
            ),
    },

    sets: {
        list: (name: string, filename: string) =>
            request<AnnotationSets>('GET', `${project(name)}/images/${encodeURIComponent(filename)}/sets`),
        create: (name: string, filename: string, start: 'blank' | 'predictions' | 'final') =>
            request<AnnotationSet>('POST', `${project(name)}/images/${encodeURIComponent(filename)}/sets`,
                                   { json: { start } }),
        async annotations(name: string, setId: number): Promise<Annotation[]> {
            const body = await request<{ annotations: WireAnnotation[] }>(
                'GET', `${project(name)}/sets/${setId}/annotations`);
            return body.annotations.map((a) => fromServer(a, false));
        },
        /** Replace the set's objects; `submit` marks it done, without it the set is a draft again. */
        save: (name: string, setId: number, annotations: Annotation[], submit: boolean) =>
            request<AnnotationSet>('PUT', `${project(name)}/sets/${setId}/annotations`,
                                   { json: { annotations: annotations.map(toServer), submit } }),
        remove: (name: string, setId: number) => request<null>('DELETE', `${project(name)}/sets/${setId}`),
        /** Every submitted set matched object by object; `ai` counts the predictions as one more.
         *  `runId` picks one prediction run as the model participant. */
        async compare(name: string, filename: string, ai: boolean, runId: string | null = null): Promise<Comparison> {
            type Wire = Omit<CompareObject, 'members' | 'merged'> & {
                members: Record<string, WireAnnotation>; merged: WireAnnotation;
            };
            const body = await request<Omit<Comparison, 'objects'> & { objects: Wire[] }>(
                'GET', `${project(name)}/images/${encodeURIComponent(filename)}/compare`,
                { query: { ai, run_id: runId } });
            return {
                ...body,
                objects: body.objects.map((o) => ({
                    ...o,
                    members: Object.fromEntries(Object.entries(o.members).map(([k, a]) => [k, fromServer(a, false)])),
                    merged: fromServer(o.merged, false),
                })),
            };
        },
    },

    /** The labelling guide, and whether the signed-in person has read this version of it. */
    guide: {
        get: (name: string) => request<Guide>('GET', `${project(name)}/guide`),
        acknowledge: (name: string, version: number) =>
            request<Guide>('POST', `${project(name)}/guide/ack`, { json: { version } }),
    },

    comments: {
        list: (name: string, filename: string) =>
            request<ImageComment[]>('GET', `${project(name)}/images/${encodeURIComponent(filename)}/comments`),
        /** ``issue`` files it as an issue under a category; ``at`` pins it to a point, in pixels. */
        add: (name: string, filename: string, body: string, parentId: number | null,
              { issue, at }: { issue?: IssueCategory; at?: { x: number; y: number } } = {}) =>
            request<ImageComment>('POST', `${project(name)}/images/${encodeURIComponent(filename)}/comments`,
                                  { json: { body, parent_id: parentId, ...(issue ? { kind: 'issue', category: issue } : {}),
                                            ...(at ?? {}) } }),
        resolve: (name: string, commentId: number, resolved: boolean) =>
            request<ImageComment>('PATCH', `${project(name)}/comments/${commentId}`, { json: { resolved } }),
        remove: (name: string, commentId: number) => request<null>('DELETE', `${project(name)}/comments/${commentId}`),
    },

    flags: {
        open: (name: string, filename: string) =>
            request<ReviewFlag[]>('GET', `${project(name)}/flags`, { query: { image: filename } }),
        resolve: (name: string, flagId: number) =>
            request<ReviewFlag>('POST', `${project(name)}/flags/${flagId}/resolve`, { json: { resolution: '' } }),
    },

    /** The team workflow: your queue, claims, skips, review decisions and assignments. */
    workflow: {
        queue: (name: string, kind: QueueKind) =>
            request<QueueState>('GET', `${project(name)}/queue`, { query: { kind } }),
        next: (name: string, kind: QueueKind, options: {
            order?: string; threshold?: number; task?: string | null; runId?: string | null;
        } = {}) =>
            request<NextTask>('POST', `${project(name)}/queue/next`, {
                query: {
                    kind,
                    order: options.order && options.order !== 'default' ? options.order : undefined,
                    threshold: options.order && options.order !== 'default' ? options.threshold : undefined,
                    task: options.task ?? undefined,
                    run_id: options.runId ?? undefined,
                },
            }),
        claim: (name: string, filename: string) =>
            request<ImageTask>('POST', `${project(name)}/images/${encodeURIComponent(filename)}/claim`),
        release: (name: string, filename: string, { keepalive = false } = {}) =>
            request<null>('POST', `${project(name)}/images/${encodeURIComponent(filename)}/release`, { keepalive }),
        skip: (name: string, filename: string, reason: string, kind: QueueKind) =>
            request<ImageTask>('POST', `${project(name)}/images/${encodeURIComponent(filename)}/skip`,
                               { json: { reason, kind } }),
        review: (name: string, filename: string,
                 decision: { decision: 'accept' | 'reject'; comment?: string; category?: IssueCategory }) =>
            request<ImageTask>('POST', `${project(name)}/images/${encodeURIComponent(filename)}/review`,
                               { json: decision }),
        assign: (name: string, images: string[], to: string[], { split = false, kind = 'annotate' as QueueKind } = {}) =>
            request<AssignmentResult>('POST', `${project(name)}/assignments`, { json: { images, to, split, kind } }),
    },

    videos: {
        list: (name: string) => request<VideoSummary[]>('GET', `${project(name)}/videos`),
        frames: (name: string, videoId: number) =>
            request<FrameSummary[]>('GET', `${project(name)}/videos/${videoId}/frames`),
        async annotations(name: string, videoId: number) {
            const body = await request<Record<string, {
                annotations: WireAnnotation[]; predictions: WireAnnotation[];
            }>>('GET', `${project(name)}/videos/${videoId}/annotations`);
            const byFrame: Record<string, { annotations: Annotation[]; preannotations: Annotation[] }> = {};
            for (const [frame, group] of Object.entries(body)) {
                byFrame[frame] = {
                    annotations: group.annotations.map((a) => fromServer(a, false)),
                    preannotations: group.predictions.map((a) => fromServer(a, true)),
                };
            }
            return byFrame;
        },
        /** A draft keeps the proposals sent with it as proposals rather than accepting them. */
        saveFrameAnnotations: (
            name: string, videoId: number, frameNumber: number, annotations: Annotation[], draft = false,
        ) =>
            request<{ saved: number }>(
                'PUT', `${project(name)}/videos/${videoId}/frames/${frameNumber}/annotations`,
                { json: { annotations: annotations.map(toServer), draft } },
            ),
        track: (name: string, videoId: number, body: TrackRequest) =>
            request<JobStatus>('POST', `${project(name)}/videos/${videoId}/tracking`, { json: body }),
        trackingOptions: () => request<TrackingOptions>('GET', '/tracking'),
        tracks: (name: string, videoId: number) =>
            request<VideoTrack[]>('GET', `${project(name)}/videos/${videoId}/tracks`),
        createTrack: (name: string, videoId: number, label: string, attributes?: Record<string, unknown>) =>
            request<VideoTrack>('POST', `${project(name)}/videos/${videoId}/tracks`,
                                { json: { label, ...(attributes ? { attributes } : {}) } }),
        updateTrack: (name: string, trackId: number, body: { label?: string; attributes?: Record<string, unknown> }) =>
            request<VideoTrack>('PATCH', `${project(name)}/tracks/${trackId}`, { json: body }),
        setTrackAttribute: (
            name: string, trackId: number, key: string, value: unknown,
            fromFrame?: number | null, until: FrameAttributeRange = 'next',
        ) => request<TrackAttributeResult>('PATCH', `${project(name)}/tracks/${trackId}/attributes`,
            { json: { key, value, ...(fromFrame != null ? { from_frame: fromFrame } : {}), until } }),
    },

    depth: {
        models: (name: string) => request<DepthModel[]>('GET', `${project(name)}/depth/models`),
        estimate: (name: string, filename: string, body: Record<string, unknown> = {}) =>
            request<DepthInfo>('POST', `${project(name)}/images/${encodeURIComponent(filename)}/depth`,
                               { json: body }),
        get: (name: string, filename: string) =>
            request<DepthInfo>('GET', `${project(name)}/images/${encodeURIComponent(filename)}/depth`),
        /** Omit `hfov` to get the camera the depth backend inferred. */
        camera: (name: string, filename: string, hfov?: number) =>
            request<Camera>('GET', `${project(name)}/images/${encodeURIComponent(filename)}/camera`,
                            hfov === undefined ? {} : { query: { hfov } }),
        /** Stand a 3D box in a rectangle drawn on the photograph, or fit one to an outline. */
        lift: (name: string, filename: string, rect: Record<string, unknown>) =>
            request<Box3D>('POST', `${project(name)}/images/${encodeURIComponent(filename)}/box3d`,
                           { json: rect }),
        /** The packed point cloud. Binary, so it bypasses `request`'s JSON path. */
        cloud: async (
            name: string, filename: string,
            query: Record<string, string | number | boolean>,
        ) => {
            const response = await send(
                'GET', `${project(name)}/images/${encodeURIComponent(filename)}/pointcloud`, { query },
            );
            if (!response.ok) throw new Error(`Point cloud failed: ${response.status}`);
            return response.arrayBuffer();
        },
        estimateAll: (name: string, body: Record<string, unknown> = {}) =>
            request<JobStatus>('POST', `${project(name)}/depth`, { json: body }),
    },

    /** 3D scenes: their state, and boxes fitted to their points. */
    scenes: {
        get: (name: string, filename: string) =>
            request<SceneInfo>('GET', `${project(name)}/scenes/${encodeURIComponent(filename)}`),
        convert: (name: string, filename: string, upAxis: UpAxis) =>
            request<JobStatus>('POST', `${project(name)}/scenes/${encodeURIComponent(filename)}/convert`,
                               { json: { up_axis: upAxis } }),
        /** Level the view on another up; the points and boxes keep their coordinates. */
        setUp: (name: string, filename: string, up: SceneUp) =>
            request<SceneInfo>('POST', `${project(name)}/scenes/${encodeURIComponent(filename)}/up`,
                               { json: { up } }),
        clickBox: (name: string, filename: string, point: [number, number, number]) =>
            request<Box3D>('POST', `${project(name)}/scenes/${encodeURIComponent(filename)}/click-box`,
                           { json: { point } }),
        fitBox: (name: string, filename: string, box: Box3D) =>
            request<Box3D>('POST', `${project(name)}/scenes/${encodeURIComponent(filename)}/fit-box`,
                           { json: box }),
        /** A converted scene's bytes, as they arrive: `data_url` from `get`. */
        stream: (dataUrl: string, signal: AbortSignal) => send('GET', dataUrl, { root: '', signal }),
    },

    /** One-click segmentation, answered by the server's SAM 2.1. */
    segment: {
        click: (name: string, filename: string, body: Record<string, unknown>) =>
            request<SegmentResult>('POST', `${project(name)}/images/${encodeURIComponent(filename)}/segment`,
                                   { json: body }),
        prepare: (name: string, filename: string, client: string) =>
            request<null>('POST', `${project(name)}/images/${encodeURIComponent(filename)}/segment/prepare`,
                          { json: { client } }),
        heartbeat: (client: string) => request<null>('POST', '/segment/heartbeat', { json: { client } }),
        /** For pagehide: a beacon still goes out while the page is being torn down. */
        releaseUrl: () => `${BASE}/segment/release`,
    },

    annotations: {
        /** Delete by any combination of scope: image, video, frame range, predictions-only. */
        deleteRange: (name: string, query: RequestOptions['query']) =>
            request<{ deleted: number }>('DELETE', `${project(name)}/annotations`, { query }),
    },

    predictions: {
        start: (name: string, body: Record<string, unknown>) =>
            request<JobStatus>('POST', `${project(name)}/predictions`, { json: body }),
        accept: (name: string, body: { min_confidence: number; video_id?: number | null; run_id?: string | null }) =>
            request<{ accepted: number }>('POST', `${project(name)}/predictions/accept`, { json: body }),
        discard: (name: string) => request<{ deleted: number }>('DELETE', `${project(name)}/predictions`),
    },

    /** Prediction runs, their evaluation against the Final set, and uncertainty ordering. */
    runs: {
        list: (name: string, query: { task?: string | null; kind?: string | null; limit?: number } = {}) =>
            request<PredictionRunOut[]>('GET', `${project(name)}/runs`, { query }),
        get: (name: string, runId: string) =>
            request<PredictionRunOut>('GET', `${project(name)}/runs/${encodeURIComponent(runId)}`),
        evaluate: (name: string, runId: string, body: EvaluationRequest) =>
            request<EvaluationOut>('POST', `${project(name)}/runs/${encodeURIComponent(runId)}/evaluate`, { json: body }),
        evaluations: (name: string, query: { run_id?: string | null; limit?: number } = {}) =>
            request<EvaluationOut[]>('GET', `${project(name)}/evaluations`, { query }),
        evaluation: (name: string, evaluationId: number) =>
            request<EvaluationOut>('GET', `${project(name)}/evaluations/${evaluationId}`),
        uncertainty: (name: string, query: {
            order?: string; threshold?: number; run_id?: string | null; task?: string | null;
            limit?: number; offset?: number;
        } = {}) => request<UncertaintyOut>('GET', `${project(name)}/uncertainty`, { query }),
    },

    jobs: {
        list: () => request<JobStatus[]>('GET', '/jobs'),
        get: (jobId: string) => request<JobStatus>('GET', `/jobs/${jobId}`),
        cancel: (jobId: string) => request<JobStatus>('DELETE', `/jobs/${jobId}`),
    },

    /** The project.json document: tasks, item fields, columns and versions. */
    schema: {
        get: (name: string, version?: number) =>
            request<ProjectSchemaDocument>('GET', `${project(name)}/schema`, { query: { version } }),
        update: (name: string, body: SchemaUpdate) =>
            request<SchemaApplyResult>('PUT', `${project(name)}/schema`, { json: body }),
        versions: (name: string) => request<SchemaVersionOut[]>('GET', `${project(name)}/schema/versions`),
    },

    /** The template gallery: built-in and saved project.json templates. */
    templates: {
        list: () => request<TemplateInfo[]>('GET', '/templates'),
        get: (key: string) => request<TemplateInfo>('GET', `/templates/${encodeURIComponent(key)}`),
        create: (body: TemplateCreate) => request<TemplateInfo>('POST', '/templates', { json: body }),
        remove: (key: string) => request<null>('DELETE', `/templates/${encodeURIComponent(key)}`),
    },

    /** Custom grid columns (the schema document holds the same definitions). */
    columns: {
        list: (name: string) => request<ProjectColumnOut[]>('GET', `${project(name)}/columns`),
        add: (name: string, body: ColumnCreate) =>
            request<ProjectColumnOut>('POST', `${project(name)}/columns`, { json: body }),
        update: (name: string, key: string, body: Partial<ColumnCreate>) =>
            request<ProjectColumnOut>('PATCH', `${project(name)}/columns/${encodeURIComponent(key)}`, { json: body }),
        remove: (name: string, key: string) =>
            request<null>('DELETE', `${project(name)}/columns/${encodeURIComponent(key)}`),
    },

    /** Item responses: item fields and, on video, timeline events and segments. */
    responses: {
        get: (name: string, itemId: number, set = 0) =>
            request<ItemResponseOut>('GET', `${project(name)}/items/${itemId}/response`, { query: { set } }),
        save: (name: string, itemId: number, body: ItemResponseSave,
               { set = 0, draft = false, ifMatch = null }: { set?: number; draft?: boolean; ifMatch?: string | null } = {}) =>
            request<ItemResponseOut>('PUT', `${project(name)}/items/${itemId}/response`,
                                    { query: { set, draft }, json: body, headers: ifMatch ? { 'If-Match': ifMatch } : {} }),
        validate: (name: string, itemId: number, body: ItemResponseSave, set = 0) =>
            request<ResponseValidation>('POST', `${project(name)}/items/${itemId}/response:validate`,
                                        { query: { set }, json: body }),
    },

    /** Read-only item metadata. */
    items: {
        setMeta: (name: string, itemId: number, meta: Record<string, unknown>, replace = false) =>
            request<{ item_id: number; kind: string; filename: string; meta: Record<string, unknown> }>(
                'PATCH', `${project(name)}/items/${itemId}/meta`, { json: { meta, replace } }),
        setMetaBulk: (name: string, items: Array<{ filename: string; meta: Record<string, unknown> }>, merge = true) =>
            request<{ updated: number; missing: string[] }>('POST', `${project(name)}/items/meta`,
                                                               { json: { items, merge } }),
    },
};

const TERMINAL_STATES = new Set(['completed', 'failed', 'cancelled']);

/** Poll a job until it finishes, reporting progress as it goes. */
export async function waitForJob(
    jobId: string,
    onProgress?: (status: JobStatus) => void,
    intervalMs = 1000,
): Promise<JobStatus> {
    for (;;) {
        const status = await api.jobs.get(jobId);
        onProgress?.(status);
        if (TERMINAL_STATES.has(status.state)) return status;
        await new Promise((resolve) => setTimeout(resolve, intervalMs));
    }
}

/** A file the server sent, held in the page until it is saved. */
export interface ReceivedFile {
    blob: Blob;
    name: string;
}

/** Read a streamed Response into a file, named as the server named it. */
export async function receiveFile(response: Response, fallbackName: string): Promise<ReceivedFile> {
    const blob = await response.blob();
    const disposition = response.headers.get('Content-Disposition') ?? '';
    const match = disposition.match(/filename="?([^";]+)"?/);
    return { blob, name: match ? match[1] : fallbackName };
}

/** Hand a file to the browser's downloads. */
export function saveFile({ blob, name }: ReceivedFile): void {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    // Revoked once the browser has started on it.
    window.setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}
