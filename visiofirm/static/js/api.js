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
/** How often a busy server is asked again before its answer is shown. */
const BUSY_RETRIES = 3;
/**
 * Ask again when the server says it is busy and for how long (a 503 with
 * Retry-After, as when another change holds the database). A POST is left to
 * its caller: part of it may have been done.
 */
async function patiently(ask, method) {
    for (let attempt = 0;; attempt++) {
        const response = await ask();
        const wait = Number(response.headers.get('Retry-After') ?? NaN);
        if (response.status !== 503 || method === 'POST' || attempt === BUSY_RETRIES || !(wait <= 30))
            return response;
        await new Promise((resolve) => window.setTimeout(resolve, wait * 1000));
    }
}
/** Raise the server's message rather than a bare status code, as an {@link ApiError}. */
async function send(method, path, options = {}) {
    const url = new URL((options.root ?? BASE) + path, window.location.origin);
    for (const [key, value] of Object.entries(options.query ?? {})) {
        if (value === undefined || value === null)
            continue;
        if (Array.isArray(value)) {
            for (const part of value)
                url.searchParams.append(key, String(part));
        }
        else {
            url.searchParams.set(key, String(value));
        }
    }
    const init = { method, headers: { ...options.headers }, signal: options.signal, keepalive: options.keepalive };
    if (options.json !== undefined) {
        init.headers = { ...init.headers, 'Content-Type': 'application/json' };
        init.body = JSON.stringify(options.json);
    }
    else if (options.form !== undefined) {
        init.body = options.form;
    }
    const response = await patiently(() => {
        const started = performance.now();
        return fetch(url, init).then((answer) => {
            recordRequest(method, url.pathname, answer.status, performance.now() - started);
            return answer;
        });
    }, method);
    if (response.ok)
        return response;
    let body = {};
    try {
        body = (await response.json());
    }
    catch {
        // A non-JSON error body (a proxy's page) still leaves the status text worth reporting.
    }
    const error = new ApiError(body.detail || response.statusText, response.status, body.error ?? null, body.request_id ?? response.headers.get('X-Request-ID'), body.incident ?? null, body.context ?? {});
    if (response.status >= 500)
        reportFailedRequest(error, method, url.pathname);
    throw error;
}
export async function request(method, path, options = {}) {
    const response = await send(method, path, options);
    return response.status === 204 ? null : response.json();
}
// ---------------------------------------------------------------- annotations
/** Task id to key: the server answers with ids, and is told keys. */
const taskKeys = new Map();
/** The editor's tasks, so its annotations can be read and written by task key. */
export function rememberTasks(tasks) {
    taskKeys.clear();
    for (const task of tasks)
        taskKeys.set(task.id, task.key);
}
function fromServer(annotation, isPrediction = false) {
    const out = {
        id: annotation.id,
        image_id: annotation.image_id,
        type: annotation.type,
        label: annotation.label,
        rotation: annotation.rotation || 0,
        isPreannotation: isPrediction,
    };
    if (isPrediction && annotation.confidence !== null)
        out.confidence = annotation.confidence;
    if (isPrediction && annotation.origin)
        out.origin = annotation.origin;
    if (annotation.run_id)
        out.run_id = annotation.run_id;
    const task = annotation.task_id === null ? undefined : taskKeys.get(annotation.task_id);
    if (task)
        out.task = task;
    if (annotation.bbox) {
        const [x, y, width, height] = annotation.bbox;
        Object.assign(out, { x, y, width, height });
    }
    if (annotation.box3d)
        out.box3d = annotation.box3d;
    if (annotation.attributes)
        out.attributes = { ...annotation.attributes };
    if (annotation.track_id != null)
        out.track_id = annotation.track_id;
    if (annotation.keypoints?.length) {
        out.keypoints = annotation.keypoints.map(([x, y, v]) => [x, y, (v === 1 || v === 0 ? v : 2)]);
    }
    else if (annotation.type === 'keypoints' && annotation.geometry?.points) {
        out.keypoints = annotation.geometry.points.map(([x, y, v]) => [x, y, (v === 1 || v === 0 ? v : 2)]);
    }
    if (annotation.geometry)
        out.geometry = { ...annotation.geometry };
    if (annotation.type === 'polyline' && annotation.geometry?.points) {
        out.points = annotation.geometry.points.map(([x, y]) => ({ x, y }));
        out.closed = false;
    }
    if (annotation.type === 'point' && annotation.geometry) {
        out.points = [{ x: Number(annotation.geometry.x), y: Number(annotation.geometry.y) }];
    }
    if (annotation.mask)
        out.mask = annotation.mask;
    if (annotation.segmentation?.length) {
        const flat = annotation.segmentation[0];
        out.points = [];
        for (let i = 0; i + 1 < flat.length; i += 2)
            out.points.push({ x: flat[i], y: flat[i + 1] });
        out.closed = true;
    }
    if (annotation.text != null)
        out.text = annotation.text;
    if (annotation.reading_order != null)
        out.readingOrder = annotation.reading_order;
    if (annotation.text_meta)
        out.textMeta = annotation.text_meta;
    if (!isPrediction && annotation.confidence !== null)
        out.confidence = annotation.confidence;
    return out;
}
export function toServer(annotation) {
    const out = {
        label: annotation.label,
        type: annotation.type,
        rotation: annotation.rotation || 0,
    };
    // A 3D box is the whole geometry, and the server's 3D path rejects an
    // annotation without one -- so it is written before anything else.
    if (annotation.box3d)
        out.box3d = annotation.box3d;
    if (annotation.mask)
        out.mask = annotation.mask;
    if (annotation.attributes !== undefined)
        out.attributes = annotation.attributes;
    if (annotation.keypoints)
        out.keypoints = annotation.keypoints.map(([x, y, v]) => [x, y, v]);
    if (annotation.geometry && !['keypoints', 'polyline', 'point'].includes(annotation.type)) {
        out.geometry = annotation.geometry;
    }
    // The editor moves x/y/width/height and points; those are the geometry.
    if (annotation.type === 'keypoints') {
        // sent above as keypoints; the box is derived server-side
    }
    else if (annotation.points?.length)
        out.points = annotation.points;
    else if (Number.isFinite(annotation.width)) {
        out.bbox = [annotation.x, annotation.y, annotation.width, annotation.height];
    }
    if (annotation.isPreannotation) {
        out.confidence = annotation.confidence ?? annotation.textMeta?.confidence ?? 1;
        if (annotation.origin)
            out.origin = annotation.origin;
    }
    if (annotation.text !== undefined)
        out.text = annotation.text;
    if (annotation.readingOrder !== undefined)
        out.reading_order = annotation.readingOrder;
    if (annotation.textMeta) {
        // Keep a prediction's confidence in text_meta too, so acceptance does not lose it.
        const meta = annotation.isPreannotation && annotation.confidence !== undefined
            ? { ...annotation.textMeta, confidence: annotation.textMeta.confidence ?? annotation.confidence }
            : annotation.textMeta;
        out.text_meta = meta;
    }
    if (annotation.task)
        out.task = annotation.task;
    if (annotation.track_id != null)
        out.track_id = annotation.track_id;
    if (annotation.run_id)
        out.run_id = annotation.run_id;
    return out;
}
const project = (name) => `/projects/${encodeURIComponent(name)}`;
const org = (slug) => `/orgs/${encodeURIComponent(slug)}`;
/** Query parameters for the image listing: custom columns, sort and filters. */
function filterParams(query) {
    const values = [...(query.filters ?? []), ...(query.filter ? [JSON.stringify(query.filter)] : [])];
    return values.length ? values : undefined;
}
function imageQuery(query) {
    const { filters, filter, columns, ...rest } = query;
    const combined = filterParams({ filters, filter, order: query.order });
    return {
        ...rest,
        ...(columns !== undefined ? { columns: columns.join(',') } : {}),
        ...(combined ? { filter: combined } : {}),
    };
}
/** Query parameters for the endpoints that count or position images under the same filters. */
function filterQuery(query) {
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
    devices: () => request('GET', '/devices'),
    models: () => request('GET', '/models'),
    /** What a task can be: the registry's annotation types. */
    annotationTypes: () => request('GET', '/annotation-types'),
    tasks: {
        list: (name, archived = false) => request('GET', `${project(name)}/tasks`, { query: { archived } }),
        add: (name, body) => request('POST', `${project(name)}/tasks`, { json: body }),
        update: (name, key, body) => request('PATCH', `${project(name)}/tasks/${encodeURIComponent(key)}`, { json: body }),
        /** Delete an empty task; one holding annotations is archived when ``archive``, refused otherwise. */
        remove: (name, key, archive = false) => request('DELETE', `${project(name)}/tasks/${encodeURIComponent(key)}`, { query: { archive } }),
    },
    me: () => request('GET', '/me'),
    orgs: {
        list: () => request('GET', '/orgs'),
        create: (name) => request('POST', '/orgs', { json: { name } }),
        members: (slug) => request('GET', `${org(slug)}/members`),
        setMember: (slug, username, role) => request('PUT', `${org(slug)}/members`, { json: { username, role } }),
        removeMember: (slug, username) => request('DELETE', `${org(slug)}/members/${encodeURIComponent(username)}`),
        invitations: (slug) => request('GET', `${org(slug)}/invitations`),
        invite: (slug, email, role, expiresInDays) => request('POST', `${org(slug)}/invitations`, {
            json: { email, role, expires_in_days: expiresInDays },
        }),
        cancelInvitation: (slug, id) => request('DELETE', `${org(slug)}/invitations/${id}`),
        setLogo(slug, file) {
            const form = new FormData();
            form.append('file', file);
            return request('PUT', `${org(slug)}/logo`, { form });
        },
        removeLogo: (slug) => request('DELETE', `${org(slug)}/logo`),
    },
    uploads: {
        create: () => request('POST', '/uploads'),
        /** Several whole files in one request; each is accepted or rejected on its own. */
        batch(uploadId, files, signal) {
            const form = new FormData();
            for (const file of files)
                form.append('files', file, file.name);
            return request('POST', `/uploads/${uploadId}/batch`, { form, signal });
        },
        putChunk(uploadId, part, signal) {
            const form = new FormData();
            form.append('file_id', part.fileId);
            form.append('chunk_index', String(part.chunkIndex));
            form.append('chunk', part.blob, part.filename);
            return request('PUT', `/uploads/${uploadId}/chunks`, { form, signal });
        },
        assemble(uploadId, file, signal) {
            const form = new FormData();
            form.append('file_id', file.fileId);
            form.append('filename', file.filename);
            form.append('total_chunks', String(file.totalChunks));
            return request('POST', `/uploads/${uploadId}/files`, { form, signal });
        },
        inspectAnnotations: (uploadId, classes) => request('GET', `/uploads/${uploadId}/annotations`, { query: { classes } }),
        discard: (uploadId) => request('DELETE', `/uploads/${uploadId}`),
    },
    projects: {
        list: () => request('GET', '/projects'),
        suggestName: () => request('GET', '/projects/suggest-name'),
        searchText: (name, q, { limit = 200, task = null } = {}) => request('GET', `${project(name)}/text`, { query: { q, limit, task } }),
        create: (body) => request('POST', '/projects', { json: body }),
        statistics: (name) => request('GET', `${project(name)}/statistics`),
        classBalance: (name) => request('GET', `${project(name)}/class-balance`),
        classes: (name) => request('GET', `${project(name)}/classes`),
        addClasses: (name, classes) => request('POST', `${project(name)}/classes`, { json: { classes } }),
        importUpload: (name, body) => request('POST', `${project(name)}/imports`, { json: body }),
        exportDataset: (name, body, signal) => send('POST', `${project(name)}/exports`, { json: body, signal }),
        classSchema: (name, className, task) => request('GET', `${project(name)}/classes/${encodeURIComponent(className)}/schema`, { query: { task: task ?? undefined } }),
        setClassSchema: (name, className, body, task) => request('PUT', `${project(name)}/classes/${encodeURIComponent(className)}/schema`, { query: { task: task ?? undefined }, json: body }),
    },
    images: {
        /** Every save of an image, of its final annotation and of each person's own, newest first. */
        history: (name, filename) => request('GET', `${project(name)}/images/${encodeURIComponent(filename)}/history`),
        /** One bounded page: `after` (the previous page's cursor) to walk on, `offset` to jump. */
        page: (name, query) => request('GET', `${project(name)}/images/page`, { query: imageQuery(query) }),
        counts: (name, query) => request('GET', `${project(name)}/images/counts`, { query: filterQuery(query) }),
        position: (name, filename, query) => request('GET', `${project(name)}/images/position`, { query: { ...filterQuery(query), order: query.sort ?? query.order, filename } }),
        remove: (name, images) => request('DELETE', `${project(name)}/images`, { json: { images } }),
        gridView: (name) => request('GET', `${project(name)}/grid-view`),
        saveGridView: (name, view) => request('PUT', `${project(name)}/grid-view`, { json: view }),
        archive: (name, images, signal) => send('POST', `${project(name)}/images/archive`, { json: { images }, signal }),
        /** Bulk action on selected images or all matching a filter tree; returns the job. */
        bulk: (name, body) => request('POST', `${project(name)}/images/bulk`, { json: body }),
        /** Report active seconds for one image visit; keepalive sends it as the page closes. */
        logTime: async (name, filename, seconds, keepalive = false) => {
            const path = `${project(name)}/images/${encodeURIComponent(filename)}/time`;
            if (keepalive) {
                await send('POST', path, { json: { seconds }, keepalive });
                return;
            }
            await request('POST', path, { json: { seconds } });
        },
        analytics: (name, query = {}) => request('GET', `${project(name)}/analytics`, { query }),
        analyticsCsv: (name, query = {}) => send('GET', `${project(name)}/analytics`, { query: { ...query, format: 'csv' } }),
        /** Download a kept export the bulk export job prepared. */
        downloadExport: (url) => send('GET', url, { root: '' }),
        async annotations(name, filename) {
            const body = await request('GET', `${project(name)}/images/${encodeURIComponent(filename)}/annotations`);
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
        saveAnnotations: (name, filename, annotations, { draft = false, ifMatch = null } = {}) => request('PUT', `${project(name)}/images/${encodeURIComponent(filename)}/annotations`, { json: { annotations: annotations.map(toServer), draft }, headers: ifMatch ? { 'If-Match': ifMatch } : {} }),
        /** OCR one image or one region of it now; nothing is stored. */
        ocr: (name, filename, body) => request('POST', `${project(name)}/images/${encodeURIComponent(filename)}/ocr`, { json: body }),
        /** Number the image's text regions 1..n in this order. */
        readingOrder: (name, filename, annotationIds, task) => request('POST', `${project(name)}/images/${encodeURIComponent(filename)}/reading-order`, { json: { annotation_ids: annotationIds, ...(task ? { task } : {}) } }),
    },
    sets: {
        list: (name, filename) => request('GET', `${project(name)}/images/${encodeURIComponent(filename)}/sets`),
        create: (name, filename, start) => request('POST', `${project(name)}/images/${encodeURIComponent(filename)}/sets`, { json: { start } }),
        async annotations(name, setId) {
            const body = await request('GET', `${project(name)}/sets/${setId}/annotations`);
            return body.annotations.map((a) => fromServer(a, false));
        },
        /** Replace the set's objects; `submit` marks it done, without it the set is a draft again. */
        save: (name, setId, annotations, submit) => request('PUT', `${project(name)}/sets/${setId}/annotations`, { json: { annotations: annotations.map(toServer), submit } }),
        remove: (name, setId) => request('DELETE', `${project(name)}/sets/${setId}`),
        /** Every submitted set matched object by object; `ai` counts the predictions as one more.
         *  `runId` picks one prediction run as the model participant. */
        async compare(name, filename, ai, runId = null) {
            const body = await request('GET', `${project(name)}/images/${encodeURIComponent(filename)}/compare`, { query: { ai, run_id: runId } });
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
        get: (name) => request('GET', `${project(name)}/guide`),
        acknowledge: (name, version) => request('POST', `${project(name)}/guide/ack`, { json: { version } }),
    },
    comments: {
        list: (name, filename) => request('GET', `${project(name)}/images/${encodeURIComponent(filename)}/comments`),
        /** ``issue`` files it as an issue under a category; ``at`` pins it to a point, in pixels. */
        add: (name, filename, body, parentId, { issue, at } = {}) => request('POST', `${project(name)}/images/${encodeURIComponent(filename)}/comments`, { json: { body, parent_id: parentId, ...(issue ? { kind: 'issue', category: issue } : {}),
                ...(at ?? {}) } }),
        resolve: (name, commentId, resolved) => request('PATCH', `${project(name)}/comments/${commentId}`, { json: { resolved } }),
        remove: (name, commentId) => request('DELETE', `${project(name)}/comments/${commentId}`),
    },
    flags: {
        open: (name, filename) => request('GET', `${project(name)}/flags`, { query: { image: filename } }),
        resolve: (name, flagId) => request('POST', `${project(name)}/flags/${flagId}/resolve`, { json: { resolution: '' } }),
    },
    /** The team workflow: your queue, claims, skips, review decisions and assignments. */
    workflow: {
        queue: (name, kind) => request('GET', `${project(name)}/queue`, { query: { kind } }),
        next: (name, kind, options = {}) => request('POST', `${project(name)}/queue/next`, {
            query: {
                kind,
                order: options.order && options.order !== 'default' ? options.order : undefined,
                threshold: options.order && options.order !== 'default' ? options.threshold : undefined,
                task: options.task ?? undefined,
                run_id: options.runId ?? undefined,
            },
        }),
        claim: (name, filename) => request('POST', `${project(name)}/images/${encodeURIComponent(filename)}/claim`),
        release: (name, filename, { keepalive = false } = {}) => request('POST', `${project(name)}/images/${encodeURIComponent(filename)}/release`, { keepalive }),
        skip: (name, filename, reason, kind) => request('POST', `${project(name)}/images/${encodeURIComponent(filename)}/skip`, { json: { reason, kind } }),
        review: (name, filename, decision) => request('POST', `${project(name)}/images/${encodeURIComponent(filename)}/review`, { json: decision }),
        assign: (name, images, to, { split = false, kind = 'annotate' } = {}) => request('POST', `${project(name)}/assignments`, { json: { images, to, split, kind } }),
    },
    videos: {
        list: (name) => request('GET', `${project(name)}/videos`),
        frames: (name, videoId) => request('GET', `${project(name)}/videos/${videoId}/frames`),
        async annotations(name, videoId) {
            const body = await request('GET', `${project(name)}/videos/${videoId}/annotations`);
            const byFrame = {};
            for (const [frame, group] of Object.entries(body)) {
                byFrame[frame] = {
                    annotations: group.annotations.map((a) => fromServer(a, false)),
                    preannotations: group.predictions.map((a) => fromServer(a, true)),
                };
            }
            return byFrame;
        },
        /** A draft keeps the proposals sent with it as proposals rather than accepting them. */
        saveFrameAnnotations: (name, videoId, frameNumber, annotations, draft = false) => request('PUT', `${project(name)}/videos/${videoId}/frames/${frameNumber}/annotations`, { json: { annotations: annotations.map(toServer), draft } }),
        track: (name, videoId, body) => request('POST', `${project(name)}/videos/${videoId}/tracking`, { json: body }),
        trackingOptions: () => request('GET', '/tracking'),
        tracks: (name, videoId) => request('GET', `${project(name)}/videos/${videoId}/tracks`),
        createTrack: (name, videoId, label, attributes) => request('POST', `${project(name)}/videos/${videoId}/tracks`, { json: { label, ...(attributes ? { attributes } : {}) } }),
        updateTrack: (name, trackId, body) => request('PATCH', `${project(name)}/tracks/${trackId}`, { json: body }),
        setTrackAttribute: (name, trackId, key, value, fromFrame, until = 'next') => request('PATCH', `${project(name)}/tracks/${trackId}/attributes`, { json: { key, value, ...(fromFrame != null ? { from_frame: fromFrame } : {}), until } }),
    },
    depth: {
        models: (name) => request('GET', `${project(name)}/depth/models`),
        estimate: (name, filename, body = {}) => request('POST', `${project(name)}/images/${encodeURIComponent(filename)}/depth`, { json: body }),
        get: (name, filename) => request('GET', `${project(name)}/images/${encodeURIComponent(filename)}/depth`),
        /** Omit `hfov` to get the camera the depth backend inferred. */
        camera: (name, filename, hfov) => request('GET', `${project(name)}/images/${encodeURIComponent(filename)}/camera`, hfov === undefined ? {} : { query: { hfov } }),
        /** Stand a 3D box in a rectangle drawn on the photograph, or fit one to an outline. */
        lift: (name, filename, rect) => request('POST', `${project(name)}/images/${encodeURIComponent(filename)}/box3d`, { json: rect }),
        /** The packed point cloud. Binary, so it bypasses `request`'s JSON path. */
        cloud: async (name, filename, query) => {
            const response = await send('GET', `${project(name)}/images/${encodeURIComponent(filename)}/pointcloud`, { query });
            if (!response.ok)
                throw new Error(`Point cloud failed: ${response.status}`);
            return response.arrayBuffer();
        },
        estimateAll: (name, body = {}) => request('POST', `${project(name)}/depth`, { json: body }),
    },
    /** 3D scenes: their state, and boxes fitted to their points. */
    scenes: {
        get: (name, filename) => request('GET', `${project(name)}/scenes/${encodeURIComponent(filename)}`),
        convert: (name, filename, upAxis) => request('POST', `${project(name)}/scenes/${encodeURIComponent(filename)}/convert`, { json: { up_axis: upAxis } }),
        /** Level the view on another up; the points and boxes keep their coordinates. */
        setUp: (name, filename, up) => request('POST', `${project(name)}/scenes/${encodeURIComponent(filename)}/up`, { json: { up } }),
        clickBox: (name, filename, point) => request('POST', `${project(name)}/scenes/${encodeURIComponent(filename)}/click-box`, { json: { point } }),
        fitBox: (name, filename, box) => request('POST', `${project(name)}/scenes/${encodeURIComponent(filename)}/fit-box`, { json: box }),
        /** A converted scene's bytes, as they arrive: `data_url` from `get`. */
        stream: (dataUrl, signal) => send('GET', dataUrl, { root: '', signal }),
    },
    /** One-click segmentation, answered by the server's SAM 2.1. */
    segment: {
        click: (name, filename, body) => request('POST', `${project(name)}/images/${encodeURIComponent(filename)}/segment`, { json: body }),
        prepare: (name, filename, client) => request('POST', `${project(name)}/images/${encodeURIComponent(filename)}/segment/prepare`, { json: { client } }),
        heartbeat: (client) => request('POST', '/segment/heartbeat', { json: { client } }),
        /** For pagehide: a beacon still goes out while the page is being torn down. */
        releaseUrl: () => `${BASE}/segment/release`,
    },
    annotations: {
        /** Delete by any combination of scope: image, video, frame range, predictions-only. */
        deleteRange: (name, query) => request('DELETE', `${project(name)}/annotations`, { query }),
    },
    predictions: {
        start: (name, body) => request('POST', `${project(name)}/predictions`, { json: body }),
        accept: (name, body) => request('POST', `${project(name)}/predictions/accept`, { json: body }),
        discard: (name) => request('DELETE', `${project(name)}/predictions`),
    },
    /** Prediction runs, their evaluation against the Final set, and uncertainty ordering. */
    runs: {
        list: (name, query = {}) => request('GET', `${project(name)}/runs`, { query }),
        get: (name, runId) => request('GET', `${project(name)}/runs/${encodeURIComponent(runId)}`),
        evaluate: (name, runId, body) => request('POST', `${project(name)}/runs/${encodeURIComponent(runId)}/evaluate`, { json: body }),
        evaluations: (name, query = {}) => request('GET', `${project(name)}/evaluations`, { query }),
        evaluation: (name, evaluationId) => request('GET', `${project(name)}/evaluations/${evaluationId}`),
        uncertainty: (name, query = {}) => request('GET', `${project(name)}/uncertainty`, { query }),
    },
    jobs: {
        list: () => request('GET', '/jobs'),
        get: (jobId) => request('GET', `/jobs/${jobId}`),
        cancel: (jobId) => request('DELETE', `/jobs/${jobId}`),
    },
    /** The project.json document: tasks, item fields, columns and versions. */
    schema: {
        get: (name, version) => request('GET', `${project(name)}/schema`, { query: { version } }),
        update: (name, body) => request('PUT', `${project(name)}/schema`, { json: body }),
        versions: (name) => request('GET', `${project(name)}/schema/versions`),
    },
    /** The template gallery: built-in and saved project.json templates. */
    templates: {
        list: () => request('GET', '/templates'),
        get: (key) => request('GET', `/templates/${encodeURIComponent(key)}`),
        create: (body) => request('POST', '/templates', { json: body }),
        remove: (key) => request('DELETE', `/templates/${encodeURIComponent(key)}`),
    },
    /** Custom grid columns (the schema document holds the same definitions). */
    columns: {
        list: (name) => request('GET', `${project(name)}/columns`),
        add: (name, body) => request('POST', `${project(name)}/columns`, { json: body }),
        update: (name, key, body) => request('PATCH', `${project(name)}/columns/${encodeURIComponent(key)}`, { json: body }),
        remove: (name, key) => request('DELETE', `${project(name)}/columns/${encodeURIComponent(key)}`),
    },
    /** Item responses: item fields and, on video, timeline events and segments. */
    responses: {
        get: (name, itemId, set = 0) => request('GET', `${project(name)}/items/${itemId}/response`, { query: { set } }),
        save: (name, itemId, body, { set = 0, draft = false, ifMatch = null } = {}) => request('PUT', `${project(name)}/items/${itemId}/response`, { query: { set, draft }, json: body, headers: ifMatch ? { 'If-Match': ifMatch } : {} }),
        validate: (name, itemId, body, set = 0) => request('POST', `${project(name)}/items/${itemId}/response:validate`, { query: { set }, json: body }),
    },
    /** Read-only item metadata. */
    items: {
        setMeta: (name, itemId, meta, replace = false) => request('PATCH', `${project(name)}/items/${itemId}/meta`, { json: { meta, replace } }),
        setMetaBulk: (name, items, merge = true) => request('POST', `${project(name)}/items/meta`, { json: { items, merge } }),
    },
};
const TERMINAL_STATES = new Set(['completed', 'failed', 'cancelled']);
/** Poll a job until it finishes, reporting progress as it goes. */
export async function waitForJob(jobId, onProgress, intervalMs = 1000) {
    for (;;) {
        const status = await api.jobs.get(jobId);
        onProgress?.(status);
        if (TERMINAL_STATES.has(status.state))
            return status;
        await new Promise((resolve) => setTimeout(resolve, intervalMs));
    }
}
/** Read a streamed Response into a file, named as the server named it. */
export async function receiveFile(response, fallbackName) {
    const blob = await response.blob();
    const disposition = response.headers.get('Content-Disposition') ?? '';
    const match = disposition.match(/filename="?([^";]+)"?/);
    return { blob, name: match ? match[1] : fallbackName };
}
/** Hand a file to the browser's downloads. */
export function saveFile({ blob, name }) {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    // Revoked once the browser has started on it.
    window.setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}
//# sourceMappingURL=api.js.map