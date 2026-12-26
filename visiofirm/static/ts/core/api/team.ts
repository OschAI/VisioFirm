/** The team's work: each person's own pass, comments, flags and queues. */
import type {
    Annotation, AnnotationSet, AnnotationSets, AssignmentResult, CompareObject, Comparison, ImageComment, ImageTask,
    IssueCategory, NextTask, QueueKind, QueueState, ReviewFlag, WireAnnotation,
} from '../types.js';
import { ANSWER_MS, request } from '../http.js';
import { fromServer, toServer } from './wire.js';
import { project, segment } from './paths.js';

export const sets = {
    list: (name: string, filename: string) =>
        request<AnnotationSets>('GET', `${project(name)}/images/${segment(filename)}/sets`, { limit: ANSWER_MS }),
    create: (name: string, filename: string, start: 'blank' | 'predictions' | 'final') =>
        request<AnnotationSet>('POST', `${project(name)}/images/${segment(filename)}/sets`,
                               { json: { start }, limit: ANSWER_MS }),
    async annotations(name: string, setId: number): Promise<Annotation[]> {
        const body = await request<{ annotations: WireAnnotation[] }>(
            'GET', `${project(name)}/sets/${setId}/annotations`, { limit: ANSWER_MS });
        return body.annotations.map((a) => fromServer(a, false));
    },
    /** Replace the set's objects; `submit` marks it done, without it the set is a draft again. */
    save: (name: string, setId: number, annotations: Annotation[], submit: boolean) =>
        request<AnnotationSet>('PUT', `${project(name)}/sets/${setId}/annotations`,
                               { json: { annotations: annotations.map(toServer), submit }, limit: ANSWER_MS }),
    /** Every submitted set matched object by object; `ai` counts the predictions as one more.
     *  `runId` picks one model run as the model participant. */
    async compare(name: string, filename: string, ai: boolean, runId: string | null = null): Promise<Comparison> {
        type Wire = Omit<CompareObject, 'members' | 'merged'> & {
            members: Record<string, WireAnnotation>; merged: WireAnnotation;
        };
        const body = await request<Omit<Comparison, 'objects'> & { objects: Wire[] }>(
            'GET', `${project(name)}/images/${segment(filename)}/compare`,
            { query: { ai, run_id: runId } });
        return {
            ...body,
            objects: body.objects.map((o) => ({
                ...o,
                members: Object.fromEntries(Object.entries(o.members).map(([k, a]) => [k, fromServer(a, false)])),
                merged: fromServer(o.merged, false),
            })),
        };
    },
};

export const comments = {
    list: (name: string, filename: string) =>
        request<ImageComment[]>('GET', `${project(name)}/images/${segment(filename)}/comments`),
    /** ``issue`` files it as an issue under a category; ``at`` pins it to a point, in pixels. */
    add: (name: string, filename: string, body: string, parentId: number | null,
          { issue, at }: { issue?: IssueCategory; at?: { x: number; y: number } } = {}) =>
        request<ImageComment>('POST', `${project(name)}/images/${segment(filename)}/comments`,
                              { json: { body, parent_id: parentId, ...(issue ? { kind: 'issue', category: issue } : {}),
                                        ...(at ?? {}) } }),
    resolve: (name: string, commentId: number, resolved: boolean) =>
        request<ImageComment>('PATCH', `${project(name)}/comments/${commentId}`, { json: { resolved } }),
    remove: (name: string, commentId: number) => request<null>('DELETE', `${project(name)}/comments/${commentId}`),
};

export const flags = {
    open: (name: string, filename: string) =>
        request<ReviewFlag[]>('GET', `${project(name)}/flags`, { query: { image: filename } }),
    resolve: (name: string, flagId: number) =>
        request<ReviewFlag>('POST', `${project(name)}/flags/${flagId}/resolve`, { json: { resolution: '' } }),
};

/** The team workflow: your queue, claims, skips, review decisions and assignments. */
export const workflow = {
    queue: (name: string, kind: QueueKind) =>
        request<QueueState>('GET', `${project(name)}/queue`, { query: { kind } }),
    next: (name: string, kind: QueueKind, options: {
        order?: string; threshold?: number; task?: string | null; runId?: string | null;
    } = {}) =>
        request<NextTask>('POST', `${project(name)}/queue/next`, {
            query: {
                kind,
                order: options.order && options.order !== 'default' ? options.order : undefined,
                threshold: options.order && options.order !== 'default' ? options.threshold : undefined,
                task: options.task ?? undefined,
                run_id: options.runId ?? undefined,
            },
        }),
    claim: (name: string, filename: string) =>
        request<ImageTask>('POST', `${project(name)}/images/${segment(filename)}/claim`),
    release: (name: string, filename: string, { keepalive = false } = {}) =>
        request<null>('POST', `${project(name)}/images/${segment(filename)}/release`, { keepalive }),
    skip: (name: string, filename: string, reason: string, kind: QueueKind) =>
        request<ImageTask>('POST', `${project(name)}/images/${segment(filename)}/skip`,
                           { json: { reason, kind } }),
    review: (name: string, filename: string,
             decision: { decision: 'accept' | 'reject'; comment?: string; category?: IssueCategory }) =>
        request<ImageTask>('POST', `${project(name)}/images/${segment(filename)}/review`,
                           { json: decision }),
    assign: (name: string, images: string[], to: string[], { split = false, kind = 'annotate' }: { split?: boolean; kind?: QueueKind } = {}) =>
        request<AssignmentResult>('POST', `${project(name)}/assignments`, { json: { images, to, split, kind } }),
};
