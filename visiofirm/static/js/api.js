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
/** Raise the server's message rather than a bare status code. */
async function send(method, path, options = {}) {
    const url = new URL((options.root ?? BASE) + path, window.location.origin);
    for (const [key, value] of Object.entries(options.query ?? {})) {
        if (value !== undefined && value !== null)
            url.searchParams.set(key, String(value));
    }
    const init = { method, headers: {}, signal: options.signal };
    if (options.json !== undefined) {
        init.headers = { 'Content-Type': 'application/json' };
        init.body = JSON.stringify(options.json);
    }
    else if (options.form !== undefined) {
        init.body = options.form;
    }
    const response = await fetch(url, init);
    if (response.ok)
        return response;
    let detail = response.statusText;
    try {
        const body = await response.json();
        detail = body.detail || detail;
        if (body.incident)
            detail += ` (incident ${body.incident})`;
    }
    catch {
        // A non-JSON error body still leaves the status text worth reporting.
    }
    throw new Error(detail);
}
export async function request(method, path, options = {}) {
    const response = await send(method, path, options);
    return response.status === 204 ? null : response.json();
}
// ---------------------------------------------------------------- annotations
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
    if (annotation.bbox) {
        const [x, y, width, height] = annotation.bbox;
        Object.assign(out, { x, y, width, height });
    }
    if (annotation.box3d)
        out.box3d = annotation.box3d;
    if (annotation.mask)
        out.mask = annotation.mask;
    if (annotation.segmentation?.length) {
        const flat = annotation.segmentation[0];
        out.points = [];
        for (let i = 0; i + 1 < flat.length; i += 2)
            out.points.push({ x: flat[i], y: flat[i + 1] });
        out.closed = true;
    }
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
    // The editor moves x/y/width/height and points; those are the geometry.
    if (annotation.points?.length)
        out.points = annotation.points;
    else if (Number.isFinite(annotation.width)) {
        out.bbox = [annotation.x, annotation.y, annotation.width, annotation.height];
    }
    if (annotation.isPreannotation) {
        out.confidence = annotation.confidence ?? 1;
        if (annotation.origin)
            out.origin = annotation.origin;
    }
    return out;
}
const project = (name) => `/projects/${encodeURIComponent(name)}`;
const org = (slug) => `/orgs/${encodeURIComponent(slug)}`;
// --------------------------------------------------------------------- server
export const api = {
    devices: () => request('GET', '/devices'),
    models: () => request('GET', '/models'),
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
        create: (body) => request('POST', '/projects', { json: body }),
        statistics: (name) => request('GET', `${project(name)}/statistics`),
        classBalance: (name) => request('GET', `${project(name)}/class-balance`),
        classes: (name) => request('GET', `${project(name)}/classes`),
        addClasses: (name, classes) => request('POST', `${project(name)}/classes`, { json: { classes } }),
        importUpload: (name, body) => request('POST', `${project(name)}/imports`, { json: body }),
        exportDataset: (name, body) => send('POST', `${project(name)}/exports`, { json: body }),
    },
    images: {
        /** One bounded page: `after` (the previous page's cursor) to walk on, `offset` to jump. */
        page: (name, query) => request('GET', `${project(name)}/images/page`, { query: { ...query } }),
        counts: (name, query) => request('GET', `${project(name)}/images/counts`, { query: { status: query.status, search: query.search } }),
        position: (name, filename, query) => request('GET', `${project(name)}/images/position`, { query: { ...query, filename } }),
        remove: (name, images) => request('DELETE', `${project(name)}/images`, { json: { images } }),
        archive: (name, images) => send('POST', `${project(name)}/images/archive`, { json: { images } }),
        async annotations(name, filename) {
            const body = await request('GET', `${project(name)}/images/${encodeURIComponent(filename)}/annotations`);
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
        saveAnnotations: (name, filename, annotations, { draft = false } = {}) => request('PUT', `${project(name)}/images/${encodeURIComponent(filename)}/annotations`, { json: { annotations: annotations.map(toServer), draft } }),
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
    jobs: {
        list: () => request('GET', '/jobs'),
        get: (jobId) => request('GET', `/jobs/${jobId}`),
        cancel: (jobId) => request('DELETE', `/jobs/${jobId}`),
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
/** Trigger a browser download from a streamed Response. */
export async function downloadResponse(response, fallbackName) {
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
//# sourceMappingURL=api.js.map