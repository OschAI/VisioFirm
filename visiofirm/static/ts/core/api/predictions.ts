/** Predictions, the runs that made them, one-click segmentation, and jobs. */
import type { Box3D, EvaluationOut, EvaluationRequest, JobStatus, Mask, PredictionRunOut } from '../types.js';
import { ANSWER_MS, BASE, request } from '../http.js';
import { project, segment as part } from './paths.js';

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

/** One-click segmentation, answered by the server's SAM 2.1. */
export const segment = {
    click: (name: string, filename: string, body: Record<string, unknown>) =>
        request<SegmentResult>('POST', `${project(name)}/images/${part(filename)}/segment`,
                               { json: body }),
    prepare: (name: string, filename: string, client: string) =>
        request<null>('POST', `${project(name)}/images/${part(filename)}/segment/prepare`,
                      { json: { client } }),
    heartbeat: (client: string) => request<null>('POST', '/segment/heartbeat', { json: { client } }),
    /** For pagehide: a beacon still goes out while the page is being torn down. */
    releaseUrl: () => `${BASE}/segment/release`,
};

export const annotations = {
    /** Delete these, annotations and predictions; `changed` is how many were still there. */
    delete: (name: string, ids: readonly number[]) =>
        request<{ changed: number }>('POST', `${project(name)}/annotations/delete`, { json: { annotation_ids: ids }, limit: ANSWER_MS }),
};

export const predictions = {
    start: (name: string, body: Record<string, unknown>) =>
        request<JobStatus>('POST', `${project(name)}/predictions`, { json: body }),
    accept: (name: string, body: { min_confidence: number; video_id?: number | null; run_id?: string | null }) =>
        request<{ accepted: number }>('POST', `${project(name)}/predictions/accept`, { json: body, limit: ANSWER_MS }),
};

/** Model runs, and their evaluation against the Final set. */
export const runs = {
    list: (name: string, query: { task?: string | null; kind?: string | null; limit?: number } = {}) =>
        request<PredictionRunOut[]>('GET', `${project(name)}/runs`, { query }),
    evaluate: (name: string, runId: string, body: EvaluationRequest) =>
        request<EvaluationOut>('POST', `${project(name)}/runs/${part(runId)}/evaluate`, { json: body }),
    evaluations: (name: string, query: { run_id?: string | null; limit?: number } = {}) =>
        request<EvaluationOut[]>('GET', `${project(name)}/evaluations`, { query }),
    evaluation: (name: string, evaluationId: number) =>
        request<EvaluationOut>('GET', `${project(name)}/evaluations/${evaluationId}`),
};

export const jobs = {
    list: () => request<JobStatus[]>('GET', '/jobs'),
    get: (jobId: string) => request<JobStatus>('GET', `/jobs/${jobId}`),
    cancel: (jobId: string) => request<JobStatus>('DELETE', `/jobs/${jobId}`),
};
