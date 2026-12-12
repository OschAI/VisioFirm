import { api } from './api.js';
import type { UploadProgress } from './types.js';

/**
 * Resumable uploads.
 *
 * Large videos cannot be sent in one request, so files go up as chunks and the
 * server assembles them. The upload id is minted server-side; each file gets a
 * deterministic id derived from its identity, which is what makes resuming
 * work -- the previous version generated a fresh random id per attempt, so the
 * "resume from chunk N" lookup always answered zero and every retry re-sent
 * the whole file.
 */

const CHUNK_BYTES = 8 * 1024 * 1024;
const MAX_CONCURRENT_CHUNKS = 4;
const MAX_ATTEMPTS = 4;
const BACKOFF_MS = 500;

/** Stable across attempts and page reloads, and valid for the server's id rules. */
function fileIdFor(file: File): string {
    return `${file.name}-${file.size}-${file.lastModified}`
        .replace(/[^A-Za-z0-9_-]/g, '_')
        .slice(-64);
}

async function withRetry<T>(task: () => Promise<T>, describe: string): Promise<T> {
    let lastError: unknown;
    for (let attempt = 0; attempt < MAX_ATTEMPTS; attempt++) {
        try {
            return await task();
        } catch (error) {
            lastError = error;
            if (attempt < MAX_ATTEMPTS - 1) {
                await new Promise((resolve) => setTimeout(resolve, BACKOFF_MS * 2 ** attempt));
            }
        }
    }
    const reason = lastError instanceof Error ? lastError.message : String(lastError);
    throw new Error(`${describe} failed after ${MAX_ATTEMPTS} attempts: ${reason}`);
}

/**
 * Upload every file and return the upload id to create or extend a project with.
 * `onProgress` receives a Map of filename to {uploaded, total}.
 */
export async function uploadFiles(
    files: readonly File[],
    onProgress: (progress: UploadProgress) => void = () => {},
): Promise<string> {
    const { upload_id: uploadId } = await api.uploads.create();
    const progress: UploadProgress = new Map(
        files.map((file) => [file.name, { uploaded: 0, total: file.size }]),
    );

    for (const file of files) {
        if (file.size === 0) continue;

        const fileId = fileIdFor(file);
        const totalChunks = Math.ceil(file.size / CHUNK_BYTES);
        const fileProgress = progress.get(file.name);

        // Chunks already on the server from an interrupted attempt.
        let alreadySent = 0;
        try {
            const status = await api.uploads.status(uploadId);
            alreadySent = Math.min(status.pending_chunks?.[fileId] ?? 0, totalChunks);
        } catch {
            // A fresh upload has no status yet; start from the beginning.
        }
        if (alreadySent) {
            fileProgress.uploaded = Math.min(alreadySent * CHUNK_BYTES, file.size);
            onProgress(progress);
        }

        const pending: Array<() => Promise<void>> = [];
        for (let index = alreadySent; index < totalChunks; index++) {
            const start = index * CHUNK_BYTES;
            const end = Math.min(start + CHUNK_BYTES, file.size);
            pending.push(async () => {
                await withRetry(
                    () => api.uploads.putChunk(uploadId, {
                        fileId, chunkIndex: index,
                        blob: file.slice(start, end), filename: file.name,
                    }),
                    `Chunk ${index} of ${file.name}`,
                );
                fileProgress.uploaded += end - start;
                onProgress(progress);
            });
        }

        for (let i = 0; i < pending.length; i += MAX_CONCURRENT_CHUNKS) {
            await Promise.all(pending.slice(i, i + MAX_CONCURRENT_CHUNKS).map((task) => task()));
        }

        await withRetry(
            () => api.uploads.assemble(uploadId, { fileId, filename: file.name, totalChunks }),
            `Assembling ${file.name}`,
        );
    }

    return uploadId;
}
