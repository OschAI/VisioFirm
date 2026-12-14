import type {
    Account, Annotation, AnnotationFileSummary, Mask, AnnotationPage, DeviceInfo, FrameSummary,
    Box3D, Camera, DepthInfo, DepthModel, ImageCounts, ImagePage, ImageQuery, ImportResult, Invitation, InvitationCreated, JobStatus, Member,
    ModelCatalog,
    Organisation, ProjectDetail, SceneInfo, SceneUp, UpAxis,
    ClassBalance, ProjectStatistics, ProjectSummary, Role, BatchStored, TrackingOptions, TrackRequest, VideoSummary, WireAnnotation,
} from './types.js';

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

export interface RequestOptions {
    json?: unknown;
    form?: FormData;
    query?: Record<string, string | number | boolean | undefined | null>;
    signal?: AbortSignal;
    /** What ``path`` is under; the sign-in routes sit outside the API. */
    root?: string;
}

/** Raise the server's message rather than a bare status code. */
async function send(method: string, path: string, options: RequestOptions = {}): Promise<Response> {
    const url = new URL((options.root ?? BASE) + path, window.location.origin);
    for (const [key, value] of Object.entries(options.query ?? {})) {
        if (value !== undefined && value !== null) url.searchParams.set(key, String(value));
    }

    const init: RequestInit = { method, headers: {}, signal: options.signal };
    if (options.json !== undefined) {
        init.headers = { 'Content-Type': 'application/json' };
        init.body = JSON.stringify(options.json);
    } else if (options.form !== undefined) {
        init.body = options.form;
    }

    const response = await fetch(url, init);
    if (response.ok) return response;

    let detail = response.statusText;
    try {
        const body = await response.json();
        detail = body.detail || detail;
        if (body.incident) detail += ` (incident ${body.incident})`;
    } catch {
        // A non-JSON error body still leaves the status text worth reporting.
    }
    throw new Error(detail);
}

export async function request<T>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
    const response = await send(method, path, options);
    return response.status === 204 ? (null as T) : (response.json() as Promise<T>);
}

// ---------------------------------------------------------------- annotations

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

    if (annotation.bbox) {
        const [x, y, width, height] = annotation.bbox;
        Object.assign(out, { x, y, width, height });
    }
    if (annotation.box3d) out.box3d = annotation.box3d;
    if (annotation.mask) out.mask = annotation.mask;
    if (annotation.segmentation?.length) {
        const flat = annotation.segmentation[0];
        out.points = [];
        for (let i = 0; i + 1 < flat.length; i += 2) out.points.push({ x: flat[i], y: flat[i + 1] });
        out.closed = true;
    }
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
    // The editor moves x/y/width/height and points; those are the geometry.
    if (annotation.points?.length) out.points = annotation.points;
    else if (Number.isFinite(annotation.width)) {
        out.bbox = [annotation.x, annotation.y, annotation.width, annotation.height];
    }
    if (annotation.isPreannotation) {
        out.confidence = annotation.confidence ?? 1;
        if (annotation.origin) out.origin = annotation.origin;
    }
    return out;
}

const project = (name: string): string => `/projects/${encodeURIComponent(name)}`;
const org = (slug: string): string => `/orgs/${encodeURIComponent(slug)}`;

// --------------------------------------------------------------------- server

export const api = {
    devices: () => request<DeviceInfo>('GET', '/devices'),
    models: () => request<ModelCatalog>('GET', '/models'),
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
        create: (body: Record<string, unknown>) => request<ProjectDetail>('POST', '/projects', { json: body }),
        statistics: (name: string) => request<ProjectStatistics>('GET', `${project(name)}/statistics`),
        classBalance: (name: string) => request<ClassBalance>('GET', `${project(name)}/class-balance`),
        classes: (name: string) => request<string[]>('GET', `${project(name)}/classes`),
        addClasses: (name: string, classes: string[]) =>
            request<{ added: number; classes: string[] }>('POST', `${project(name)}/classes`, { json: { classes } }),
        importUpload: (name: string, body: { upload_id: string; target_fps?: number }) =>
            request<ImportResult>('POST', `${project(name)}/imports`, { json: body }),
        exportDataset: (name: string, body: Record<string, unknown>) =>
            send('POST', `${project(name)}/exports`, { json: body }),
    },

    images: {
        /** One bounded page: `after` (the previous page's cursor) to walk on, `offset` to jump. */
        page: (name: string, query: ImageQuery & { limit: number; after?: string; offset?: number }) =>
            request<ImagePage>('GET', `${project(name)}/images/page`, { query: { ...query } }),
        counts: (name: string, query: ImageQuery) =>
            request<ImageCounts>('GET', `${project(name)}/images/counts`,
                                 { query: { status: query.status, search: query.search } }),
        position: (name: string, filename: string, query: ImageQuery) =>
            request<{ index: number | null }>('GET', `${project(name)}/images/position`,
                                              { query: { ...query, filename } }),
        remove: (name: string, images: string[]) =>
            request<{ deleted: number }>('DELETE', `${project(name)}/images`, { json: { images } }),
        archive: (name: string, images: string[]) =>
            send('POST', `${project(name)}/images/archive`, { json: { images } }),
        async annotations(name: string, filename: string): Promise<AnnotationPage> {
            const body = await request<{
                annotations: WireAnnotation[]; predictions: WireAnnotation[]; reviewed: boolean;
            }>('GET', `${project(name)}/images/${encodeURIComponent(filename)}/annotations`);
            return {
                annotations: body.annotations.map((a) => fromServer(a, false)),
                preannotations: body.predictions.map((a) => fromServer(a, true)),
                reviewed: body.reviewed,
            };
        },
        /**
         * Replace an image's annotations. A plain save is an approval: every
         * item becomes the annotator's. `draft` keeps work in progress
         * instead -- proposals stay proposals and the image stays unreviewed.
         */
        saveAnnotations: (name: string, filename: string, annotations: Annotation[],
                          { draft = false }: { draft?: boolean } = {}) =>
            request<{ saved: number }>(
                'PUT', `${project(name)}/images/${encodeURIComponent(filename)}/annotations`,
                { json: { annotations: annotations.map(toServer), draft } },
            ),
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
        accept: (name: string, body: { min_confidence: number; video_id?: number | null }) =>
            request<{ accepted: number }>('POST', `${project(name)}/predictions/accept`, { json: body }),
        discard: (name: string) => request<{ deleted: number }>('DELETE', `${project(name)}/predictions`),
    },

    jobs: {
        list: () => request<JobStatus[]>('GET', '/jobs'),
        get: (jobId: string) => request<JobStatus>('GET', `/jobs/${jobId}`),
        cancel: (jobId: string) => request<JobStatus>('DELETE', `/jobs/${jobId}`),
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

/** Trigger a browser download from a streamed Response. */
export async function downloadResponse(response: Response, fallbackName: string): Promise<void> {
    const blob = await response.blob();
    const disposition = response.headers.get('Content-Disposition') ?? '';
    const match = disposition.match(/filename="?([^";]+)"?/);
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = match ? match[1] : fallbackName;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(link.href);
}
