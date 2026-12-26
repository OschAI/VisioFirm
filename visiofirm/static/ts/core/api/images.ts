/** Images: listing them, their annotations, and what is done to many at once. */
import type {
    Annotation, AnnotationPage, BulkRequest, GridView, ImageCounts, ImageHistory, ImagePage, ImageQuery, JobStatus,
    OcrRegionIn, OcrResult, ProjectAnalytics, Stage, TimeRecorded, WireAnnotation,
} from '../types.js';
import { ANSWER_MS, request, send, type QueryValue } from '../http.js';
import { fromServer, toServer } from './wire.js';
import { project, segment } from './paths.js';

/** Query parameters for the image listing: custom columns, sort and filters. */
function imageQuery(query: ImageQuery & { limit?: number; after?: string; offset?: number }): Record<string, QueryValue> {
    const { filter, columns, ...rest } = query;
    return {
        ...rest,
        ...(columns !== undefined ? { columns: columns.join(',') } : {}),
        ...(filter ? { filter: JSON.stringify(filter) } : {}),
    };
}

/** Query parameters for the endpoints that count or position images under the same filters. */
function filterQuery(query: ImageQuery): Record<string, QueryValue> {
    return {
        status: query.status,
        queue: query.queue,
        search: query.search,
        text: query.text,
        stage: query.stage,
        split: query.split,
        ...(query.filter ? { filter: JSON.stringify(query.filter) } : {}),
    };
}

export const images = {
    /** Every save of an image, of its final annotation and of each person's own, newest first. */
    history: (name: string, filename: string) =>
        request<ImageHistory>('GET', `${project(name)}/images/${segment(filename)}/history`),
    /** One bounded page: `after` (the previous page's cursor) to walk on, `offset` to jump. */
    page: (name: string, query: ImageQuery & { limit: number; after?: string; offset?: number }) =>
        request<ImagePage>('GET', `${project(name)}/images/page`, { query: imageQuery(query), limit: ANSWER_MS }),
    counts: (name: string, query: ImageQuery) =>
        request<ImageCounts>('GET', `${project(name)}/images/counts`, { query: filterQuery(query) }),
    position: (name: string, filename: string, query: ImageQuery) =>
        request<{ index: number | null }>('GET', `${project(name)}/images/position`,
                                          { query: { ...filterQuery(query), order: query.sort ?? query.order, filename } }),
    remove: (name: string, images: string[]) =>
        request<{ deleted: number }>('DELETE', `${project(name)}/images`, { json: { images } }),
    gridView: (name: string) => request<GridView>('GET', `${project(name)}/grid-view`),
    /** What is left out of `view` stays as it is. */
    saveGridView: (name: string, view: Partial<GridView>) =>
        request<GridView>('PUT', `${project(name)}/grid-view`, { json: view }),
    archive: (name: string, images: string[], signal?: AbortSignal) =>
        send('POST', `${project(name)}/images/archive`, { json: { images }, signal }),
    /** Bulk action on selected images or all matching a filter tree; returns the job. */
    bulk: (name: string, body: BulkRequest) =>
        request<JobStatus>('POST', `${project(name)}/images/bulk`, { json: body }),
    /** Report active seconds for one image visit; keepalive sends it as the page closes. */
    logTime: async (name: string, filename: string, seconds: number, keepalive = false): Promise<void> => {
        const path = `${project(name)}/images/${segment(filename)}/time`;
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
        }>('GET', `${project(name)}/images/${segment(filename)}/annotations`, { limit: ANSWER_MS });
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
     * `stage` is the one the person saw: an approval sent twice does not accept its own submission.
     */
    saveAnnotations: (name: string, filename: string, annotations: Annotation[],
                      { draft = false, ifMatch = null, stage = null }:
                          { draft?: boolean; ifMatch?: string | null; stage?: Stage | null } = {}) =>
        request<{ saved: number; etag: string | null }>(
            'PUT', `${project(name)}/images/${segment(filename)}/annotations`,
            { json: { annotations: annotations.map(toServer), draft, stage }, headers: ifMatch ? { 'If-Match': ifMatch } : {}, limit: ANSWER_MS },
        ),
    /** OCR one image or one region of it now; nothing is stored. */
    ocr: (name: string, filename: string, body: {
        region?: OcrRegionIn | null; engine?: string; languages?: string[] | null;
        granularity?: string; task?: string | null;
    }) => request<OcrResult>('POST', `${project(name)}/images/${segment(filename)}/ocr`, { json: body }),
};
