/**
 * The only way to the server: `api.images.page(...)`.
 *
 * Everything goes through `/api/v1`, so the wire format is described once
 * rather than re-derived at every call site. `api/wire.ts` is also where the two
 * annotation shapes meet: the server speaks bboxes and flat polygon rings, the
 * canvas works in discrete coordinates because that is what hit-testing and
 * dragging need.
 */
import { images } from './api/images.js';
import { orgs } from './api/organisations.js';
import { annotations, jobs, predictions, runs, segment } from './api/predictions.js';
import { guide, projects, schema, tasks, templates } from './api/projects.js';
import { responses } from './api/responses.js';
import { comments, flags, sets, workflow } from './api/team.js';
import { depth, scenes } from './api/threeD.js';
import { uploads } from './api/uploads.js';
import { videos } from './api/videos.js';
import type { AnnotationTypeInfo, DeviceInfo, JobStatus, ModelCatalog } from './types.js';
import { request } from './http.js';

export { ApiError } from './errorReporter.js';
export { call, NO_ANSWER, request, SIGNED_OUT, type QueryValue, type RequestOptions } from './http.js';
export { contentOf, rememberTasks, toServer } from './api/wire.js';
export type { SegmentResult } from './api/predictions.js';

export const api = {
    devices: () => request<DeviceInfo>('GET', '/devices'),
    models: () => request<ModelCatalog>('GET', '/models'),
    /** What a task can be: the registry's annotation types. */
    annotationTypes: () => request<AnnotationTypeInfo[]>('GET', '/annotation-types'),

    tasks, orgs, uploads, projects, images, sets, guide, comments, flags, workflow, videos, depth, scenes, segment,
    annotations, predictions, runs, jobs, schema, templates, responses,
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
