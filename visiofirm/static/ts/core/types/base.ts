/** What every part shares: media, points, JSON values and jobs. */

/** What a project annotates. */
export type Media = 'image' | 'video' | 'scene';

/** A JSON value, as stored on item responses, metadata and timeline items. */
export type JsonValue = string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue };
export type JobState = 'pending' | 'running' | 'completed' | 'failed' | 'cancelled';

export interface Point {
    x: number;
    y: number;
}

export interface JobCounts {
    done: number;
    total: number;
    /** What is counted: "images", "frames". */
    items: string | null;
}

/** Mirrors `schemas/base.py::JobStatus`. */
export interface JobStatus {
    id: string;
    kind: string;
    /** What it works on, e.g. "preannotate:<project>". */
    target: string | null;
    state: JobState;
    progress: number;
    detail: string | null;
    /** Counters the finished job reported. */
    result: Record<string, number | Record<string, number>> | null;
    /** The request that started it. */
    request_id: string | null;
    started_at: number | null;
    eta_s: number | null;
    counts: JobCounts | null;
    /** Why it failed: "cuda_oom", "internal_error", or a deliberate failure's code. */
    error_code: string | null;
    /** The incident an unexpected failure was filed under, for the administrator. */
    incident: string | null;
}
