/** Videos, their frames, and tracking through them. */
import type { Keypoint } from './annotations.js';
import type { Gpu } from './models.js';

export type TrackMethod = 'cv2' | 'interpolate' | 'sam2' | 'flow' | 'pose';
export type TrackKind = 'shape' | 'keypoints';

/** One keyframe to track from: where a person drew it, and on which frame. */
export interface TrackSeed {
    label: string;
    bbox?: [number, number, number, number];
    keypoints?: Keypoint[];
    attributes?: Record<string, unknown>;
    track_id?: number | null;
    keyframe_frame: number;
}

/** A tracking job request. Mirrors `schemas/tracks.py::TrackRequest`. */
export interface TrackRequest {
    method: TrackMethod;
    kind?: TrackKind;
    start_frame: number;
    end_frame: number;
    annotations: TrackSeed[];
    tracker_type?: string;
    use_keyframes?: boolean;
    output_type?: 'bbox' | 'mask';
    sam_model?: string;
    pose_model?: string;
    device?: string;
}

/** What the host can track with. Mirrors `schemas/tracks.py::TrackingOptions`. */
export interface TrackingOptions {
    methods: TrackMethod[];
    opencv_trackers: string[];
    /** Those a full install has besides, and the command that brings them. */
    opencv_missing: string[];
    opencv_hint: string | null;
    sam_models: string[];
    cuda_available: boolean;
    gpu: Gpu | null;
}

/** A video's persistent track. Mirrors `schemas/tracks.py::TrackOut`. */
export interface VideoTrack {
    id: number;
    video_id: number;
    label: string;
    /** Per-track attribute values (scope: track). */
    attributes: Record<string, unknown>;
    created_by: number | null;
    created_at: string | null;
}

export type FrameAttributeRange = 'next' | 'end' | 'frame';

/** Mirrors `schemas/tracks.py::TrackAttributeOut`. */
export interface TrackAttributeResult {
    track_id: number;
    key: string;
    value: unknown;
    scope: 'track' | 'frame';
    from_frame: number | null;
    until: FrameAttributeRange | null;
    frames: number[];
    updated: number;
}

export interface VideoSummary {
    id: number;
    name: string;
    url: string;
    duration: number;
    fps: number;
    frame_count: number;
    width: number;
    height: number;
    /** The tag of each frame that has no annotation. */
    empty_frame_etag: string;
    /** How many frames one save holds at most. */
    frames_at_once: number;
}

export interface FrameSummary {
    /** Of the video: its first pictures cannot be shown. */
    beginning_is_damaged: boolean;
    frame_number: number;
    timestamp: number;
    /** Where to go in the video for the frame's picture, in seconds from its first one. */
    seek_to: number;
    subsampled: boolean;
    /** Its annotation was approved. */
    reviewed: boolean;
}
