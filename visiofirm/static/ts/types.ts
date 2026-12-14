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
    | '3D Bounding Box'
    | '3D Scene'
    | 'Semantic Segmentation';

/** Which axis of a 3D scene's file points up; `auto` goes by its format. */
export type UpAxis = 'auto' | '+z' | '+y' | '-y';
/** What a converted scene's view can be levelled on: an axis, the scan's floor again, or the other way up. */
export type SceneUp = UpAxis | 'flip';

export type AnnotationKind = 'rect' | 'obbox' | 'polygon' | 'classification' | 'box3d' | 'mask';

/**
 * One class's pixels on an image, as COCO's uncompressed RLE: run lengths
 * down the columns, alternating unlabelled and labelled, unlabelled first.
 */
export interface Mask {
    /** [height, width]. */
    size: [number, number];
    counts: number[];
}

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
    mask: Mask | null;
    confidence: number | null;
    user_id: number | null;
    /** Who made it: `human`, `model:<name>`, `agent:<run>`. */
    origin: string | null;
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
    origin?: string;
    x?: number;
    y?: number;
    width?: number;
    height?: number;
    points?: Point[];
    box3d?: Box3D;
    mask?: Mask;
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

export type TrackMethod = 'cv2' | 'interpolate' | 'sam2';

/** One keyframe box to track from: where a person drew it, and on which frame. */
export interface TrackSeed {
    label: string;
    bbox: [number, number, number, number];
    keyframe_frame: number;
}

/** A tracking job request. Mirrors `schemas.py::TrackRequest`. */
export interface TrackRequest {
    method: TrackMethod;
    start_frame: number;
    end_frame: number;
    annotations: TrackSeed[];
    tracker_type?: string;
    use_keyframes?: boolean;
    output_type?: 'bbox' | 'mask';
    sam_model?: string;
    device?: string;
}

/** What the host can track with. Mirrors `schemas.py::TrackingOptions`. */
export interface TrackingOptions {
    methods: TrackMethod[];
    opencv_trackers: string[];
    sam_models: string[];
    cuda_available: boolean;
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
    members: number;
    logo_url: string | null;
}

export interface Invitation {
    id: number;
    org: string;
    email: string | null;
    role: Role;
    created_at: string;
    expires_at: string;
}

export interface InvitationCreated {
    member: Member | null;
    invitation: Invitation | null;
    link: string | null;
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
    /** On creation: uploaded files that were not imported. */
    rejected: RejectedFile[];
}

export interface ProjectStatistics {
    total_images: number;
    annotated_images: number;
    non_annotated_images: number;
    reviewed_images: number;
    class_distribution: Record<string, number>;
    annotations_per_image: number[];
}

export interface SizeBuckets {
    small: number;
    medium: number;
    large: number;
}

export interface ClassBalanceRow {
    label: string;
    instances: number;
    images: number;
    predictions: number;
    share: number;
    under_represented: boolean;
    sizes: SizeBuckets | null;
    example_image: string | null;
    frames: number | null;
    tracks: number | null;
}

/** GET /projects/{name}/class-balance: the spread of labels and what would even it out. */
export interface ClassBalance {
    setup_type: SetupType;
    unit: 'image' | 'frame';
    total_images: number;
    labelled_images: number;
    unlabelled_images: number;
    instances: number;
    predictions: number;
    objects_per_image: number;
    max_objects_per_image: number;
    imbalance_ratio: number | null;
    classes: ClassBalanceRow[];
    suggestions: string[];
}

export interface ImageSummary {
    id: number;
    filename: string;
    url: string;
    /** A small cached WebP, for grids. */
    thumbnail: string;
    width: number;
    height: number;
    annotated: boolean;
    predicted: boolean;
    reviewed: boolean;
    annotator: string | null;
}

/** The image browser's buckets: done is annotated or reviewed. */
export type ImageStatus = 'done' | 'pre_annotated' | 'unannotated';
export type ImageOrder = 'id' | '-id' | 'name' | '-name';

export interface ImageQuery {
    status?: ImageStatus;
    search?: string;
    order: ImageOrder;
}

export interface ImagePage {
    items: ImageSummary[];
    next_cursor: string | null;
}

export interface ImageCounts {
    total: number;
    done: number;
    pre_annotated: number;
    unannotated: number;
    matching: number;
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
    /** Counters the finished job reported. Mirrors `schemas.py::JobStatus`. */
    result: Record<string, number | Record<string, number>> | null;
}

export interface Account {
    id: number;
    username: string;
    email: string;
    first_name: string;
    last_name: string;
    company: string;
    avatar: string;
    has_api_key: boolean;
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

/** A file the server (or the browser, before sending) refused, and why. */
export interface RejectedFile {
    filename: string;
    reason: string;
}

export interface BatchStored {
    stored: Array<{ filename: string; size: number }>;
    rejected: RejectedFile[];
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
    rejected: RejectedFile[];
    converting_scenes: number;
}

/** The per-page configuration the server embeds in `#app-config`. */
export interface AppConfig {
    projectName: string;
    setupType?: SetupType;
    classes?: string[];
    /** Saved display settings, as stored; read through ``normalizeStyleConfig``. */
    annotationStyleConfig?: unknown;
}

