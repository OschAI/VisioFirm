/** Uploads: whole files, large files in parts, and what they hold. */
import type { AnnotationFileSummary, BatchStored } from '../types.js';
import { request } from '../http.js';

export const uploads = {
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
    inspectAnnotations: (uploadId: string, classes: readonly string[]) =>
        request<AnnotationFileSummary>('GET', `/uploads/${uploadId}/annotations`, { query: { classes: classes.map((name) => `${name}\n`).join('') } }),
    discard: (uploadId: string) => request<null>('DELETE', `/uploads/${uploadId}`),
};
