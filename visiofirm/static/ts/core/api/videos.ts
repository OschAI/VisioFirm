/** Videos: frames, tracks and tracking. */
import type {
    Annotation, FrameAttributeRange, FrameSummary, JobStatus, TrackAttributeResult, TrackRequest, TrackingOptions,
    VideoSummary, VideoTrack, WireAnnotation,
} from '../types.js';
import { ANSWER_MS, LONG_ANSWER_MS, request, send } from '../http.js';
import { fromServer, toServer } from './wire.js';
import { project } from './paths.js';

/** What a frame has, under its tag. */
interface FrameRead {
    etag: string;
    /** Its objects, new ones each time. */
    contents: () => Annotation[];
}

/** Tags by the number of their frame. */
export type FrameTags = Readonly<Record<string, string>>;

/** What a change of a whole track left: the track, if there is one, and the tags of the frames that changed. */
export interface TrackChanged {
    track: VideoTrack | null;
    etags: FrameTags;
}

/** What a frame is to have, and the tag it is to have still. */
export interface FrameContents {
    annotations: readonly Annotation[];
    etag: string;
}

export type TrackValues = Pick<VideoTrack, 'label' | 'attributes'>;
/** A track as it is to be, and as it is now: null when it is gone, and made anew under another number. */
export type TrackPutBack = TrackValues & { id: number; was: TrackValues | null };

export const videos = {
    list: (name: string) => request<VideoSummary[]>('GET', `${project(name)}/videos`),
    frames: (name: string, videoId: number) =>
        request<FrameSummary[]>('GET', `${project(name)}/videos/${videoId}/frames`),
    /** The picture of a frame that is tracked and exported; 400 for one that is damaged, or past the end. */
    picture: async (name: string, videoId: number, frameNumber: number, signal?: AbortSignal): Promise<Blob> =>
        (await send('GET', `${project(name)}/videos/${videoId}/frames/${frameNumber}/picture`, { limit: ANSWER_MS, signal })).blob(),
    /** The frames that have any. */
    async annotations(name: string, videoId: number, signal?: AbortSignal) {
        const body = await request<Record<string, {
            annotations: WireAnnotation[]; predictions: WireAnnotation[]; etag: string;
        }>>('GET', `${project(name)}/videos/${videoId}/annotations`, { limit: LONG_ANSWER_MS, signal });
        const byFrame: Record<string, FrameRead> = {};
        for (const [frame, { annotations, predictions, etag }] of Object.entries(body)) {
            const contents = (): Annotation[] =>
                [...annotations.map((a) => fromServer(a, false)), ...predictions.map((a) => fromServer(a, true))];
            byFrame[frame] = { etag, contents };
        }
        return byFrame;
    },
    /**
     * A draft keeps the proposals sent with it as proposals rather than accepting them. Refused (412) when the frame
     * has another tag by now than `ifMatch`.
     */
    saveFrameAnnotations: (
        name: string, videoId: number, frameNumber: number, annotations: readonly Annotation[], ifMatch: string, draft = false,
    ) =>
        request<{ saved: number; etag: string }>(
            'PUT', `${project(name)}/videos/${videoId}/frames/${frameNumber}/annotations`,
            { json: { annotations: annotations.map(toServer), draft }, headers: { 'If-Match': ifMatch }, limit: ANSWER_MS },
        ),
    track: (name: string, videoId: number, body: TrackRequest) =>
        request<JobStatus>('POST', `${project(name)}/videos/${videoId}/tracking`, { json: body }),
    trackingOptions: () => request<TrackingOptions>('GET', '/tracking'),
    tracks: (name: string, videoId: number, signal?: AbortSignal) =>
        request<VideoTrack[]>('GET', `${project(name)}/videos/${videoId}/tracks`, { limit: ANSWER_MS, signal }),
    createTrack: (name: string, videoId: number, label: string) =>
        request<VideoTrack>('POST', `${project(name)}/videos/${videoId}/tracks`, { json: { label }, limit: ANSWER_MS }),
    /** Give all of a track another class. Like the others with `etags`, refused (409) when a frame of it has another tag by now. */
    relabelTrack: (name: string, trackId: number, label: string, etags: FrameTags) =>
        request<VideoTrack>('PATCH', `${project(name)}/tracks/${trackId}`, { json: { label, etags }, limit: LONG_ANSWER_MS }),
    splitTrack: (name: string, trackId: number, atFrame: number, etags: FrameTags) =>
        request<TrackChanged>('POST', `${project(name)}/tracks/${trackId}/split`, { json: { at_frame: atFrame, etags }, limit: LONG_ANSWER_MS }),
    mergeTracks: (name: string, trackId: number, into: number, etags: FrameTags) =>
        request<TrackChanged>('POST', `${project(name)}/tracks/${trackId}/merge`, { json: { into, etags }, limit: LONG_ANSWER_MS }),
    deleteTrack: (name: string, trackId: number, etags: FrameTags) =>
        request<TrackChanged>('POST', `${project(name)}/tracks/${trackId}/delete`, { json: { etags }, limit: LONG_ANSWER_MS }),
    /** Save several frames, as drafts, and the tracks they are on: all of it is stored, or nothing. */
    saveFrames(name: string, videoId: number, frames: ReadonlyMap<number, FrameContents>, tracks: readonly TrackPutBack[]) {
        const sent = Object.fromEntries([...frames].map(([frame, { annotations, etag }]) =>
            [frame, { annotations: annotations.map(toServer), etag }]));
        return request<{ etags: FrameTags; tracks: Record<string, VideoTrack> }>(
            'PUT', `${project(name)}/videos/${videoId}/annotations`, { json: { frames: sent, tracks, draft: true }, limit: LONG_ANSWER_MS });
    },
    setTrackAttribute: (
        name: string, trackId: number, key: string, value: unknown,
        fromFrame?: number | null, until: FrameAttributeRange = 'next',
    ) => request<TrackAttributeResult>('PATCH', `${project(name)}/tracks/${trackId}/attributes`,
        { json: { key, value, ...(fromFrame != null ? { from_frame: fromFrame } : {}), until }, limit: ANSWER_MS }),
};
