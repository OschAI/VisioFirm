/**
 * The vocabulary the front-end shares with the server.
 *
 * These mirror the pydantic models in `visiofirm/schemas.py`. Two shapes exist
 * deliberately: `WireAnnotation` is what `/api/v1` sends and accepts, and
 * `Annotation` is what the canvas works in. `api.ts` is the only place that
 * converts between them.
 */

export type SetupType =
    | 'Bounding Box'
    | 'Oriented Bounding Box'
    | 'Segmentation'
    | 'Classification'
    | 'Video Detection'
    | 'Video Segmentation'
    | '3D Bounding Box';

export type AnnotationKind = 'rect' | 'obbox' | 'polygon' | 'classification' | 'box3d';

export type JobState = 'pending' | 'running' | 'completed' | 'failed' | 'cancelled';

export interface Point {
    x: number;
    y: number;
}

/** As it crosses the wire: geometry as a bbox tuple and/or flat polygon rings. */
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

/** The pinhole camera a point cloud was unprojected with. */
export interface Camera {
    fx: number;
    fy: number;
    cx: number;
    cy: number;
    hfov_degrees: number;
    /** True when the depth backend estimated this, rather than it being assumed. */
    inferred: boolean;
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

export interface WireAnnotation {
    id: number | null;
    image_id: number | null;
    label: string;
    type: AnnotationKind;
    bbox: [number, number, number, number] | null;
    rotation: number;
    segmentation: number[][] | null;
    box3d: Box3D | null;
    confidence: number | null;
    user_id: number | null;
}

/** As the canvas uses it: hit-testing and dragging need discrete coordinates. */
export interface Annotation {
    id?: number | null;
    image_id?: number | null;
    label: string;
    type: AnnotationKind;
    rotation: number;
    isPreannotation: boolean;
    confidence?: number;
    x?: number;
    y?: number;
    width?: number;
    height?: number;
    bbox?: number[];
    points?: Point[];
    segmentation?: number[][];
    box3d?: Box3D;
    closed?: boolean;
}

/**
 * An annotation mid-drag.
 *
 * `origX`/`origY` are the corner the pointer went down on, so a box can be
 * dragged in any direction and still resolve to a positive extent. They never
 * reach the server -- `toServer` in api.ts drops them.
 */
export interface DraftAnnotation extends Annotation {
    origX?: number;
    origY?: number;
}

/** A tracking job request. Mirrors `schemas.py::TrackRequest`. */
export interface TrackRequest {
    method: 'cv2' | 'interpolate' | 'sam2';
    start_frame: number;
    end_frame: number;
    annotations?: Annotation[];
    tracker_type?: string;
    use_keyframes?: boolean;
    output_type?: 'bbox' | 'mask';
    sam_model?: string;
    device?: string;
    bbox_padding_px?: number;
}

export interface AnnotationPage {
    annotations: Annotation[];
    preannotations: Annotation[];
    reviewed: boolean;
}

export interface ProjectSummary {
    name: string;
    setup_type: SetupType;
    created_at: string;
    image_count: number;
    annotated_count: number;
    /** Slug of the organisation that owns the project. */
    org: string;
    /** What the signed-in account may do here. */
    role: Role;
}

export type Role = 'owner' | 'editor' | 'viewer';

export interface Organisation {
    slug: string;
    name: string;
    personal: boolean;
    role: Role;
}

export interface Member {
    username: string;
    email: string;
    role: Role;
}

export interface ProjectDetail extends ProjectSummary {
    description: string;
    classes: string[];
    annotation_style: Record<string, unknown> | null;
}

export interface ProjectStatistics {
    total_images: number;
    annotated_images: number;
    non_annotated_images: number;
    reviewed_images: number;
    class_distribution: Record<string, number>;
    annotations_per_image: number[];
}

export interface ImageSummary {
    id: number;
    filename: string;
    url: string;
    width: number;
    height: number;
    annotated: boolean;
    predicted: boolean;
    reviewed: boolean;
    annotator: string | null;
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
}

export interface FrameSummary {
    frame_number: number;
    timestamp: number;
    subsampled: boolean;
}

export interface JobStatus {
    id: string;
    kind: string;
    state: JobState;
    progress: number;
    detail: string | null;
    result: unknown;
}

export interface Account {
    id: number;
    username: string;
    email: string;
    first_name: string;
    last_name: string;
    company: string;
    avatar: string;
    api_key: string | null;
}

export interface DeviceInfo {
    device: string;
    cuda_available: boolean;
    inference_installed: boolean;
}

export interface BackendInfo {
    name: string;
    available: boolean;
    description: string;
    missing: string[];
}

export interface ModelCatalog {
    segmenters: BackendInfo[];
    detectors: Record<string, string[]>;
    open_vocabulary: string[];
    device: string;
}

export interface UploadStatus {
    upload_id: string;
    files: Record<string, number>;
    pending_chunks: Record<string, number>;
}

export interface AnnotationFileSummary {
    coco_files: string[];
    yolo_files: string[];
    annotated_images: number;
    class_mapping: Record<string, string | null>;
}

export interface ImportResult {
    new_images: number;
    new_videos: number;
    annotated_images: number;
}

/** The per-page configuration the server embeds in `#app-config`. */
export interface AppConfig {
    projectName: string;
    setupType?: SetupType;
    classes?: string[];
    /** Saved display settings, as stored; read through ``normalizeStyleConfig``. */
    annotationStyleConfig?: unknown;
}

/** Progress of one in-flight upload, keyed by filename. */
export type UploadProgress = Map<string, { uploaded: number; total: number }>;
