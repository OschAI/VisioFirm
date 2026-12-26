import { api } from './api.js';
import type { RejectedFile } from './types.js';

/**
 * Uploads of any size, from one video to thousands of photos.
 *
 * One request per file is slow for a folder of photos and, behind a proxy,
 * fragile, so small files travel together in batches of a few megabytes.
 * A file too big for a batch is sent as chunks the server reassembles, which
 * keeps every request under a proxy's body limit. A few requests are in flight
 * at once, each is retried with backoff, and a batch that still fails is
 * handed back so the caller can offer to send it again.
 */

const BATCH_BYTES = 8 * 1024 * 1024;
const BATCH_FILES = 50;
const CHUNK_BYTES = 8 * 1024 * 1024;
const CONCURRENCY = 3;
const MAX_ATTEMPTS = 4;
const BACKOFF_MS = 500;

export interface UploadProgress {
    filesDone: number;
    filesTotal: number;
    bytesDone: number;
    bytesTotal: number;
}

export interface UploadOutcome {
    uploadId: string;
    stored: number;
    rejected: RejectedFile[];
    /** Files whose batch failed every attempt: pass them back in to retry. */
    failed: File[];
}

interface UploadOptions {
    /** Add to an upload already started, rather than a new one. */
    uploadId?: string | null;
    signal: AbortSignal;
    onProgress: (progress: UploadProgress) => void;
}

/** Stable across attempts, and valid for the server's id rules. */
function fileIdFor(file: File): string {
    return `${file.name}-${file.size}-${file.lastModified}`
        .replace(/[^A-Za-z0-9_-]/g, '_')
        .slice(-64);
}

async function withRetry<T>(task: () => Promise<T>, signal: AbortSignal): Promise<T> {
    for (let attempt = 1; ; attempt++) {
        signal.throwIfAborted();
        try {
            return await task();
        } catch (error) {
            if (signal.aborted || attempt === MAX_ATTEMPTS) throw error;
            await new Promise((resolve) => setTimeout(resolve, BACKOFF_MS * 2 ** (attempt - 1)));
        }
    }
}

/** Run tasks with at most `limit` in flight. */
async function runPool(tasks: Array<() => Promise<void>>, limit: number): Promise<void> {
    let next = 0;
    const worker = async () => {
        while (next < tasks.length) await tasks[next++]();
    };
    await Promise.all(Array.from({ length: Math.min(limit, tasks.length) }, worker));
}

/** Small files grouped into batches; a large file on its own. */
function plan(files: readonly File[]): File[][] {
    const batches: File[][] = [];
    let current: File[] = [];
    let bytes = 0;
    for (const file of files) {
        if (file.size > BATCH_BYTES) {
            batches.push([file]);
            continue;
        }
        if (current.length && (bytes + file.size > BATCH_BYTES || current.length === BATCH_FILES)) {
            batches.push(current);
            current = [];
            bytes = 0;
        }
        current.push(file);
        bytes += file.size;
    }
    if (current.length) batches.push(current);
    return batches;
}

async function sendInChunks(
    uploadId: string, file: File, signal: AbortSignal, onBytes: (bytes: number) => void,
): Promise<void> {
    const fileId = fileIdFor(file);
    const totalChunks = Math.ceil(file.size / CHUNK_BYTES);
    const chunks = Array.from({ length: totalChunks }, (_, index) => async () => {
        const blob = file.slice(index * CHUNK_BYTES, (index + 1) * CHUNK_BYTES);
        await withRetry(() => api.uploads.putChunk(
            uploadId, { fileId, chunkIndex: index, blob, filename: file.name }, signal,
        ), signal);
        onBytes(blob.size);
    });
    await runPool(chunks, CONCURRENCY);
    await withRetry(() => api.uploads.assemble(uploadId, { fileId, filename: file.name, totalChunks }, signal),
                    signal);
}

/** Upload every file; resolves once each has been stored, rejected or given up on. */
export async function uploadFiles(files: readonly File[], options: UploadOptions): Promise<UploadOutcome> {
    const { signal, onProgress } = options;
    const uploadId = options.uploadId ?? (await api.uploads.create()).upload_id;
    const outcome: UploadOutcome = { uploadId, stored: 0, rejected: [], failed: [] };
    const progress: UploadProgress = {
        filesDone: 0,
        filesTotal: files.length,
        bytesDone: 0,
        bytesTotal: files.reduce((sum, file) => sum + file.size, 0),
    };
    onProgress(progress);

    const tasks = plan(files).map((batch) => async () => {
        const size = batch.reduce((sum, file) => sum + file.size, 0);
        let sent = 0;
        try {
            if (batch.length === 1 && batch[0].size > BATCH_BYTES) {
                await sendInChunks(uploadId, batch[0], signal, (bytes) => {
                    sent += bytes;
                    progress.bytesDone += bytes;
                    onProgress(progress);
                });
                outcome.stored += 1;
            } else {
                const result = await withRetry(() => api.uploads.batch(uploadId, batch, signal), signal);
                outcome.stored += result.stored.length;
                outcome.rejected.push(...result.rejected);
            }
        } catch (error) {
            if (signal.aborted) throw error;
            outcome.failed.push(...batch);
        }
        progress.bytesDone += size - sent;
        progress.filesDone += batch.length;
        onProgress(progress);
    });
    await runPool(tasks, CONCURRENCY);
    return outcome;
}
