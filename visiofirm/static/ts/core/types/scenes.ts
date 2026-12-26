/** Depth maps, cameras, 3D boxes and 3D scenes. */
import type { JobStatus } from './base.js';

/** Which axis of a 3D scene's file points up; `auto` goes by its format. */
export type UpAxis = 'auto' | '+z' | '+y' | '-y';

/** What a converted scene's view can be levelled on: an axis, the scan's floor again, or the other way up. */
export type SceneUp = UpAxis | 'flip';

/**
 * An oriented 3D box, in metres, in the camera frame: +x right, +y down,
 * +z forward. Only yaw is stored — a single view does not constrain roll or
 * pitch. `length` runs along the view direction.
 */
export interface Box3D {
    cx: number;
    cy: number;
    cz: number;
    length: number;
    width: number;
    height: number;
    /** Radians about the camera's down axis. */
    yaw: number;
    /** Radians about the box's own width axis, after yaw. Absent on old boxes. */
    pitch?: number;
    /** Radians about the box's own length axis, after pitch. Absent on old boxes. */
    roll?: number;
}

/** Where an image's depth map is, and what range its 16-bit values span. */
export interface DepthInfo {
    image: string;
    model: string;
    min_depth: number;
    max_depth: number;
    width: number;
    height: number;
    url: string;
    /** The same map colour-mapped for display; what the Depth view shows. */
    preview_url: string;
    /** The camera the backend inferred, when it infers one. */
    camera: Camera | null;
}

/** One 3D scene of a `3D Scene` project, as `GET /scenes/{name}` describes it. */
export interface SceneInfo {
    scene: string;
    /** Converted: `data_url` serves it. */
    ready: boolean;
    /** Why it could not be converted. */
    error: string | null;
    /** The conversion under way. */
    job: JobStatus | null;
    points: number;
    preview_points: number;
    faces: number;
    colour: boolean;
    intensity: boolean;
    bounds_min: [number, number, number] | null;
    bounds_max: [number, number, number] | null;
    up_axis: string | null;
    /**
     * 3x3, row-major, levelling the view: levelled = rotation @ (file - origin),
     * up being the levelled frame's -y. Points and boxes stay in the file's frame.
     */
    rotation: number[] | null;
    /** What the streamed points are offsets from, in the file's frame. */
    origin: [number, number, number] | null;
    data_url: string | null;
    bytes: number;
}

/** The pinhole camera a point cloud was unprojected with. */
export interface Camera {
    fx: number;
    fy: number;
    cx: number;
    cy: number;
    hfov_degrees: number;
    /** True when the depth backend estimated this, rather than it being assumed. */
    inferred: boolean;
    /** Whether the image has a depth map yet. */
    has_depth: boolean;
}

/** One depth backend the server offers. */
export interface DepthModel {
    name: string;
    label: string;
    backend: 'moge' | 'yolo';
    parameters_m: number;
    predicts_intrinsics: boolean;
    note: string;
    default: boolean;
}
