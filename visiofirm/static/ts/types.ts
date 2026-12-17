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
    | 'Video Keypoints'
    | '3D Bounding Box'
    | '3D Scene'
    | 'Semantic Segmentation'
    | 'Multi-task'
    | 'Text Recognition (OCR)';

/** OCR text metadata carried by a text region. */
export type TextScript = 'printed' | 'handwritten';
export type Legibility = 'legible' | 'partly' | 'illegible';
export type Granularity = 'word' | 'line' | 'block';

export interface TextMeta {
    language: string;
    script: TextScript;
    legibility: Legibility;
    granularity: Granularity;
    /** The OCR model's confidence in the transcription; kept once accepted. */
    confidence?: number | null;
}

/** A local OCR engine listed by GET /models. */
export interface OcrEngineInfo {
    name: string;
    label: string;
    licence: string;
    runtime: string;
    description: string;
    available: boolean;
    missing: string[];
    default: boolean;
}

export interface OcrRegionIn {
    bbox?: [number, number, number, number];
    polygon?: number[];
    rotation?: number;
}

export interface OcrRegionOut {
    bbox: [number, number, number, number];
    polygon: number[];
    rotation: number;
    text: string;
    confidence: number | null;
    text_meta: TextMeta;
}

export interface OcrResult {
    image: string;
    engine: string;
    text: string;
    regions: OcrRegionOut[];
}

export interface ReadingOrderResult {
    image: string;
    order: number[];
    updated: number;
}

export interface TextMatch {
    image: string;
    image_id: number;
    annotation_id: number;
    text: string;
    label: string;
    reading_order: number | null;
    confidence: number | null;
    origin: string | null;
    task_id: number | null;
    is_prediction: boolean;
}

export interface TextSearch {
    q: string;
    total: number;
    matches: TextMatch[];
}

/** What a project annotates. */
export type Media = 'image' | 'video' | 'scene';

/** A JSON value, as stored on item responses, metadata and timeline items. */
export type JsonValue = string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue };

export type AttributeType =
    | 'select' | 'choice' | 'multi' | 'bool' | 'boolean'
    | 'number' | 'count' | 'rating' | 'text' | 'date' | 'datetime';

/** Show a field only when another field has one of the values given (one level). */
export interface ShowIf {
    field: string;
    equals?: JsonValue;
    in?: JsonValue[];
}

/** A count field derived from a video's event task. */
export interface DeriveEvents {
    task: string;
    mode: 'must_match' | 'suggest';
}

/** One attribute a class asks for, or an item field (project.json `fields`). */
export interface AttributeDef {
    key: string;
    type: AttributeType;
    options?: string[];
    default?: unknown;
    required?: boolean;
    scope?: 'track' | 'frame';
    hotkey?: string | null;
    description?: string | null;
    min?: number | null;
    max?: number | null;
    pattern?: string | null;
    tolerance?: number | null;
    show_if?: ShowIf | null;
    group?: string | null;
    default_from?: string | null;
    derive?: DeriveEvents | null;
}

/** One joint of a keypoint skeleton template. */
export interface SkeletonPoint {
    name: string;
    color?: string | null;
}

/** A class's keypoint template: joints in order, edges and L/R flip pairs. */
export interface Skeleton {
    name: string;
    points: SkeletonPoint[];
    edges: Array<[number, number]>;
    /** Optional colour per point (#rrggbb), in template order. */
    colors?: string[];
    flip: Array<[number, number]>;
}

export interface ClassSchema {
    name: string;
    attributes: AttributeDef[];
    skeleton: Skeleton | null;
    /** The key that picks the class: a letter or a digit, alone or with Shift. */
    hotkey?: string | null;
}

/** `visiofirm.schemas.GuideOut`. */
export interface Guide {
    guide: string;
    version: number | null;
    updated_at: string | null;
    updated_by: string | null;
    acknowledged: boolean;
    acknowledged_at: string | null;
    /** The latest version they read. */
    acknowledged_version: number | null;
}

/** One save of an image: of its final annotation (`set_id` null) or of a person's own. */
export interface SavedAnnotation {
    id: number;
    action: 'started' | 'draft' | 'submitted' | 'approved' | 'returned'
        | 'accepted' | 'edited' | 'imported' | 'merged' | 'restored';
    set_id: number | null;
    owner: string | null;
    user: string | null;
    initials: string | null;
    agent: boolean;
    mine: boolean;
    hidden: boolean;
    objects: number;
    saved_at: string;
}

export interface ImageHistory {
    saves: SavedAnnotation[];
}

/** One of a project's tasks (GET /projects/{name}/tasks). */
export interface ProjectTask {
    id: number;
    /** Unique in the project; the API, exports and the editor name the task by it. */
    key: string;
    name: string;
    /** Its annotation type's key: `box`, `obb`, `polygon`, `classification`... */
    type: string;
    type_version: number;
    config: Record<string, unknown>;
    position: number;
    archived: boolean;
    classes: string[];
    /** Each class's attributes and skeleton, keyed by class name. */
    class_schemas?: Record<string, ClassSchema>;
}

/** POST /projects/{name}/tasks, and a task of a new project. */
export interface TaskCreate {
    key: string;
    type: string;
    name?: string;
    classes?: string[];
    config?: Record<string, unknown>;
}

/** PATCH /projects/{name}/tasks/{key}: what to change. */
export interface TaskUpdate {
    name?: string;
    config?: Record<string, unknown>;
    position?: number;
    archived?: boolean;
}

/** One entry of GET /annotation-types: what a task of that type can be. */
export interface AnnotationTypeInfo {
    key: string;
    version: number;
    label: string;
    icon: string;
    media: Media[];
    scope: 'object' | 'item' | 'timeline';
    agreement: string | null;
    /** Each export format, and the media it serves. */
    export_formats: Record<string, Media[]>;
    import_formats: string[];
    preannotators: string[];
    interpolates: boolean;
    builtin: boolean;
    /** The media its tasks may share a project with other tasks on; empty: a project of its own. */
    shares: Media[];
}

/** Which axis of a 3D scene's file points up; `auto` goes by its format. */
export type UpAxis = 'auto' | '+z' | '+y' | '-y';
/** What a converted scene's view can be levelled on: an axis, the scan's floor again, or the other way up. */
export type SceneUp = UpAxis | 'flip';

export type AnnotationKind = 'rect' | 'obbox' | 'polygon' | 'classification' | 'box3d' | 'mask'
    | 'keypoints' | 'polyline' | 'point' | 'geometry';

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

/** One keypoint: [x, y, v], v = 0 not labelled, 1 occluded, 2 visible. */
export type Keypoint = [number, number, 0 | 1 | 2];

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
    /** The task it answers; see the project's tasks. */
    task_id: number | null;
    /** Keypoints: [[x, y, v], ...] in template order. */
    keypoints?: number[][] | null;
    /** Values for the class's attributes. */
    attributes?: Record<string, unknown> | null;
    /** Geometry of a registry type beyond the built-in ones (polyline, point...). */
    geometry?: Record<string, unknown> | null;
    /** OCR: the transcription. */
    text?: string | null;
    /** OCR: 1..n in the image's reading order. */
    reading_order?: number | null;
    /** OCR: language, script, legibility, granularity. */
    text_meta?: TextMeta | null;
    /** Video: the persistent track this object belongs to. */
    track_id?: number | null;
    /** The prediction run that wrote this proposal (kept on accepted annotations). */
    run_id?: string | null;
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
    /** Keypoints, in the class skeleton's template order. */
    keypoints?: Keypoint[];
    /** Values for the class's attributes, keyed by attribute key. */
    attributes?: Record<string, unknown>;
    /** Geometry of a registry type beyond the built-in ones, as the server stores it. */
    geometry?: Record<string, unknown>;
    box3d?: Box3D;
    mask?: Mask;
    closed?: boolean;
    /** Drawn in this colour instead of its class's: in Compare, the colour of who drew it. */
    tint?: string;
    /** Key of the task it answers; unset until filed (see `claim` in globals.ts). */
    task?: string;
    /** OCR: the transcription. */
    text?: string;
    /** OCR: 1..n in the image's reading order. */
    readingOrder?: number;
    /** OCR: language, script, legibility, granularity and the OCR confidence. */
    textMeta?: TextMeta;
    /** Video: the persistent track this object belongs to. */
    track_id?: number | null;
    /** The prediction run that wrote this proposal (kept on accepted annotations). */
    run_id?: string | null;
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

/** A tracking job request. Mirrors `schemas.py::TrackRequest`. */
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

/** What the host can track with. Mirrors `schemas.py::TrackingOptions`. */
export interface TrackingOptions {
    methods: TrackMethod[];
    opencv_trackers: string[];
    sam_models: string[];
    cuda_available: boolean;
}

/** A video's persistent track. Mirrors `schemas.py::TrackOut`. */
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

/** Mirrors `schemas.py::TrackAttributeOut`. */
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

export interface AnnotationPage {
    annotations: Annotation[];
    preannotations: Annotation[];
    reviewed: boolean;
    /** The final annotation's fingerprint, for If-Match; none for a pass or a comparison. */
    etag?: string | null;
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
    /** Initials of whoever approved the image. */
    annotator: string | null;
    objects: number;
    predictions: number;
    max_confidence: number | null;
    min_confidence: number | null;
    /** How unsure the predictions are on average, 0..1 (highest at confidence 0.5). */
    uncertainty: number | null;
    /** Dataset split assigned in bulk; null when unassigned. */
    split: string | null;
    /** Origin of the model or agent output: "model:yolo11n", "agent:<session>". */
    pre_annotator: string | null;
    classes: string[];
    updated_at: string | null;
    open_flags: number;
    /** People who annotated the image on their own, oldest first. */
    annotators: SetAnnotator[];
    /** Comment threads not resolved yet. */
    open_comments: number;
    /** How far the annotators agree, 0..1; null until two of them submitted. */
    agreement: number | null;
    /** The same with the predictions counted as one more annotator. */
    agreement_ai: number | null;
    /** Where the image stands in the team's workflow. */
    stage: Stage;
    /** Open tasks on the image. */
    assignees: TaskHolder[];
    /** Who has the image open now: a soft claim, never a lock. */
    claims: TaskHolder[];
    /** Open issues, the agents' review flags included. */
    open_issues: number;
    /** OCR: the image's transcription in reading order, joined by newlines. */
    transcription?: string | null;
    /** Custom column values keyed by column key. */
    columns?: Record<string, ColumnValueOut>;
}

export type Stage = 'new' | 'in_progress' | 'submitted' | 'in_review' | 'rework' | 'done';
export type QueueKind = 'annotate' | 'review';
/** How the queue picks the next image when asked for uncertainty ordering. */
export type QueueOrder = 'default' | 'least_confident' | 'margin' | 'no_predictions_above';
export type IssueCategory = 'wrong_class' | 'missing_object' | 'extra_object' | 'inaccurate_shape' | 'other';

/** Someone on an image: assigned to it (``kind``), or with it open (``since``). */
export interface TaskHolder {
    user_id: number;
    name: string;
    initials: string | null;
    kind: QueueKind | null;
    since: string | null;
}

/** One image in the team's workflow, as the signed-in person sees it. */
export interface ImageTask {
    image: string;
    stage: Stage;
    submitted_by: string | null;
    assignees: TaskHolder[];
    claims: TaskHolder[];
    /** The person may accept or reject it now. */
    can_review: boolean;
}

export interface QueueState {
    kind: QueueKind;
    remaining: number;
    assigned: number;
    submitted: number;
    task_limit: number | null;
    limit_reached: boolean;
}

export interface AssignmentResult {
    images: number;
    tasks: number;
}

export interface NextTask {
    image: ImageTask | null;
    queue: QueueState;
}

/** An agent's request that a person look at an image. */
export interface ReviewFlag {
    id: number;
    image_id: number;
    reason: string;
    origin: string | null;
    created_at: string;
    resolved_at: string | null;
}

/** One remark on an image; a reply carries the id of the comment that opened its thread. */
export interface ImageComment {
    id: number;
    /** An issue says something is wrong, under a category. */
    kind: 'comment' | 'issue';
    category: IssueCategory | null;
    image: string;
    parent_id: number | null;
    author_id: number;
    author: string;
    initials: string | null;
    body: string;
    x: number | null;
    y: number | null;
    mentions: string[];
    created_at: string;
    updated_at: string | null;
    resolved: boolean;
    mine: boolean;
}

export type SetStatus = 'draft' | 'submitted';

export interface SetAnnotator {
    user_id: number;
    initials: string | null;
    status: SetStatus;
}

/** One person's own annotation of one image. */
export interface AnnotationSet {
    id: number;
    owner_id: number;
    owner: string;
    initials: string | null;
    status: SetStatus;
    objects: number;
    updated_at: string;
    submitted_at: string | null;
    mine: boolean;
    /** Blind mode keeps its objects from you until you submit your own. */
    hidden: boolean;
}

export type CompareState = 'agreed' | 'conflict' | 'missing';

export interface CompareParticipant {
    /** "set:<id>", "final" or "ai". */
    key: string;
    name: string;
    initials: string | null;
}

/** One object as the participants drew it, matched by overlap. */
export interface CompareObject {
    state: CompareState;
    label: string;
    iou: number;
    /** OCR: largest pairwise character error rate between the members' transcriptions. */
    cer?: number | null;
    members: Record<string, Annotation>;
    merged: Annotation;
}

/** One item field's values and agreement across the participants. */
export interface FieldComparison {
    field: string;
    type: string;
    weight: number;
    values: Record<string, JsonValue>;
    agreement: number | null;
}

/** One task's agreement, with its weight in the project's weighted mean. */
export interface TaskAgreement {
    task: string;
    metric: string | null;
    weight: number;
    agreement: number | null;
}

export interface Comparison {
    participants: CompareParticipant[];
    objects: CompareObject[];
    pairwise: Array<{ a: string; b: string; f1: number }>;
    agreement: number | null;
    agreement_ai: number | null;
    fields: FieldComparison[];
    tasks: TaskAgreement[];
}

export interface AnnotationSets {
    sets: AnnotationSet[];
    blind: boolean;
    can_review: boolean;
}

/** One person's layout of one project's image browser. */
export interface GridView {
    /** Shown columns, in order; empty means the default. */
    columns: string[];
    /** Cards per row; null follows the thumbnail-size preference. */
    per_row: number | null;
    /** Saved structured filter tree (same shape as the filter= parameter). */
    filter?: FilterGroup | null;
    /** Saved sort token: updated, -confidence, col:<key>... */
    sort?: string | null;
}

/** The image browser's buckets: done is annotated or reviewed. */
export type ImageStatus = 'done' | 'pre_annotated' | 'unannotated';
export type ImageOrder =
    | 'id' | '-id' | 'name' | '-name'
    | 'updated' | '-updated'
    | 'confidence' | '-confidence'
    | 'min_confidence' | '-min_confidence'
    | 'max_confidence' | '-max_confidence'
    | 'agreement' | '-agreement' | 'agreement_ai' | '-agreement_ai'
    | 'uncertainty' | '-uncertainty'
    | 'objects' | '-objects'
    | 'comments' | '-comments';

export type FilterOp =
    | 'eq' | 'ne' | 'in' | 'not_in' | 'gte' | 'gt' | 'lte' | 'lt'
    | 'between' | 'contains' | 'has' | 'exists';

export interface FilterRule {
    key: string;
    op?: FilterOp;
    value?: unknown;
    name?: string;
    column?: string;
    task?: string;
    class?: string;
    dimension?: 'width' | 'height' | 'area' | 'min_side' | 'max_side';
    target?: 'agreement' | 'agreement_ai';
    image?: string;
    text?: string;
    min_score?: number;
    limit?: number;
    kind?: 'any' | 'comment' | 'issue';
    /** updated: the time zone its days are in. */
    tz?: string;
}

export interface FilterGroup {
    op: 'and' | 'or' | 'not';
    rules: Array<FilterRule | FilterGroup>;
}

export interface ImageQuery {
    status?: ImageStatus;
    /** Only what the signed-in person's queue holds. */
    queue?: QueueKind;
    search?: string;
    /** OCR: images carrying a transcription containing this text. */
    text?: string;
    /** Workflow stage and dataset split. */
    stage?: Stage;
    split?: string;
    order: ImageOrder;
    /** Sort: updated, confidence, agreement, uncertainty, objects, comments, col:<key>... */
    sort?: string;
    /** Custom column keys whose values come with each image. */
    columns?: string[];
    /** Custom column filters: `col.<key>[__op]=value`. */
    filters?: string[];
    /** Structured filter tree (class, attribute, tag, annotator, ... AND/OR groups). */
    filter?: FilterGroup;
}

/** One person's analytics row. */
export interface PersonAnalytics {
    user_id: number | null;
    username: string;
    name: string;
    initials: string | null;
    images: number;
    objects: number;
    time_seconds: number;
    time_per_image: number | null;
    reviews_accepted: number;
    reviews_rejected: number;
    review_accept_rate: number | null;
    predictions_accepted: number;
    predictions_rejected: number;
    accept_rate: number | null;
    agreement: number | null;
    accuracy: number | null;
}

export interface DayAnalytics {
    day: string;
    images: number;
    objects: number;
    time_seconds: number;
    reviewed: number;
    predictions_accepted: number;
    predictions_rejected: number;
}

export interface AnalyticsTotals {
    images: number;
    annotated_images: number;
    reviewed_images: number;
    objects: number;
    time_seconds: number;
    time_per_image: number | null;
    predictions_accepted: number;
    predictions_rejected: number;
    accept_rate: number | null;
    agreement: number | null;
}

export interface ProjectAnalytics {
    project: string;
    from_date: string;
    to_date: string;
    tz: string;
    totals: AnalyticsTotals;
    people: PersonAnalytics[];
    by_day: DayAnalytics[];
}

export interface TimeRecorded {
    image: string;
    recorded: number;
    total: number;
}

export interface BulkRequest {
    action: 'assign' | 'status' | 'accept_predictions' | 'discard_predictions' | 'split' | 'tag' | 'flag' | 'export' | 'delete';
    images?: string[];
    filter?: FilterGroup | null;
    queue?: QueueKind;
    to?: string[];
    kind?: QueueKind;
    split_evenly?: boolean;
    stage?: Stage;
    min_confidence?: number;
    origin?: string;
    classes?: string[];
    split?: string;
    field?: string;
    value?: unknown;
    mode?: 'set' | 'add' | 'remove';
    reason?: string;
    format?: string;
    tasks?: Record<string, string>;
    split_choices?: string[];
    split_ratios?: Record<string, number>;
    ref?: string;
    extract_frames?: boolean;
    semantic?: boolean;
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

export interface JobCounts {
    done: number;
    total: number;
    /** What is counted: "images", "frames". */
    items: string | null;
}

/** Mirrors `schemas.py::JobStatus`. */
export interface JobStatus {
    id: string;
    kind: string;
    /** What it works on, e.g. "preannotate:<project>". */
    target: string | null;
    state: JobState;
    progress: number;
    detail: string | null;
    /** Counters the finished job reported. */
    result: Record<string, number | Record<string, number>> | null;
    /** The request that started it. */
    request_id: string | null;
    started_at: number | null;
    eta_s: number | null;
    counts: JobCounts | null;
    /** Why it failed: "cuda_oom", "internal_error", or a deliberate failure's code. */
    error_code: string | null;
    /** The incident an unexpected failure was filed under, for the administrator. */
    incident: string | null;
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
    ocr?: OcrEngineInfo[];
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

export interface IgnoredAnnotationFile {
    filename: string;
    reason: string;
    skipped: number;
    total: number;
}

export interface AnnotationFileSummary {
    coco_files: string[];
    yolo_files: string[];
    annotated_images: number;
    class_mapping: Record<string, string | null>;
    ignored_files: IgnoredAnnotationFile[];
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
    /** Several people may annotate each image on their own: the editor shows their tabs. */
    annotationSets?: boolean;
    /** The signed-in person may change the project, so start a pass of their own. */
    canWrite?: boolean;
    /** A shared project: assignments, queues, claims and review. */
    workflow?: boolean;
    /** The signed-in person's id, to tell their own claims from others'. */
    userId?: number;
    /** The project allows a reason-less skip only when false. */
    skipComment?: boolean;
    /** The person may accept and reject submitted images. */
    canReview?: boolean;
    /** Who work can be given to: the usernames of the organisation's owners and editors. */
    team?: string[];
    media: Media;
    /** The project's tasks, in order, each with its classes. */
    tasks: ProjectTask[];
    /** The classes a video's editor lists, and the key of their task: the one drawn, or the first. */
    classes?: string[];
    classTask?: string;
    /** Saved display settings, as stored; read through ``normalizeStyleConfig``. */
    annotationStyleConfig?: unknown;
    /** always: predictions show on open; on_demand: hidden until a first draw or reveal. */
    revealPredictions?: 'always' | 'on_demand';
}

// ------------------------------------------------------- prediction runs and evaluation
export type RunKind = 'preannotate' | 'detect' | 'track' | 'agent' | 'import' | 'manual';

export interface PredictionRunOut {
    id: string;
    task: string | null;
    kind: RunKind;
    model: string;
    version: string | null;
    parameters: Record<string, JsonValue>;
    origin: string | null;
    created_by: number | null;
    created_by_name: string | null;
    created_at: string;
    image_count: number;
    prediction_count: number;
    by_class: Record<string, number>;
}

export interface ClassMetrics {
    label: string;
    ground_truth: number;
    predictions: number;
    tp: number;
    fp: number;
    fn: number;
    precision: number | null;
    recall: number | null;
    f1: number | null;
    ap: number | null;
    ap50: number | null;
}

export interface ConfusionMatrix {
    labels: string[];
    matrix: number[][];
}

export interface ItemErrorCounts {
    item_id: number | null;
    filename: string;
    tp: number;
    fp: number;
    fn: number;
    ground_truth: number;
    predictions: number;
}

export interface OcrLanguageMetrics {
    language: string;
    ground_truth: number;
    matched: number;
    cer: number | null;
    wer: number | null;
    accuracy: number | null;
    char_accuracy: number | null;
    word_accuracy: number | null;
}

export interface OcrMetrics {
    detection_precision: number | null;
    detection_recall: number | null;
    detection_f1: number | null;
    matched: number;
    cer: number | null;
    wer: number | null;
    languages: OcrLanguageMetrics[];
}

export interface TaskEvaluation {
    task: string;
    type: string;
    metric: string;
    ground_truth: number;
    predictions: number;
    matched: number;
    precision: number | null;
    recall: number | null;
    f1: number | null;
    map50: number | null;
    map50_95: number | null;
    accuracy: number | null;
    iou_threshold: number;
    confidence_threshold: number;
    classes: ClassMetrics[];
    confusion: ConfusionMatrix;
    items: ItemErrorCounts[];
    unannotated: number;
    ocr: OcrMetrics | null;
}

export interface EvaluationResult {
    run_id: string;
    task: string | null;
    tasks: TaskEvaluation[];
}

export interface EvaluationOut {
    id: number;
    project: string;
    run_id: string;
    baseline_run_id: string | null;
    task: string | null;
    parameters: Record<string, JsonValue>;
    created_by: number | null;
    created_by_name: string | null;
    created_at: string;
    result: EvaluationResult;
    baseline: EvaluationResult | null;
}

export interface EvaluationRequest {
    task?: string | null;
    baseline_run_id?: string | null;
    iou_threshold?: number;
    confidence_threshold?: number;
}

export interface UncertainImageOut {
    image_id: number;
    filename: string;
    predictions: number;
    max_confidence: number | null;
    margin: number | null;
    above_threshold: boolean;
}

export interface UncertaintyOut {
    order: string;
    threshold: number;
    run_id: string | null;
    items: UncertainImageOut[];
}

// ------------------------------------------------------------ project schema

export type ColumnFormat =
    | 'text' | 'number' | 'percent' | 'ratio' | 'date' | 'datetime' | 'choice' | 'boolean' | 'badge';
export type AggregateOp = 'count' | 'mean' | 'sum' | 'min' | 'max' | 'ratio' | 'text_ratio' | 'text_count';
export type PredictionStat = 'max_confidence' | 'mean_confidence' | 'min_confidence' | 'count';

export interface FieldColumnSource { type: 'field'; field: string }
export interface MetaColumnSource { type: 'meta'; meta: string }
export interface CountColumnSource { type: 'count'; task: string; cls?: string | null }
export interface AgreementColumnSource { type: 'agreement'; task?: string | null; field?: string | null }
export interface AggregateColumnSource {
    type: 'aggregate';
    task: string;
    cls?: string | null;
    field?: string | null;
    op: AggregateOp;
}
export interface PredictionColumnSource { type: 'prediction'; task: string; stat: PredictionStat; run_id?: string | null }

export type ColumnSource =
    | FieldColumnSource | MetaColumnSource | CountColumnSource
    | AgreementColumnSource | AggregateColumnSource | PredictionColumnSource;

export interface ColumnDoc {
    key: string;
    name: string;
    source: ColumnSource;
    format?: ColumnFormat | null;
    position?: number | null;
    sortable?: boolean;
    filterable?: boolean;
    show_in_grid?: boolean;
    show_in_editor?: boolean;
}

export interface ProjectColumnOut {
    id: number;
    key: string;
    name: string;
    source: ColumnSource;
    format: ColumnFormat;
    position: number;
    sortable: boolean;
    filterable: boolean;
    show_in_grid: boolean;
    show_in_editor: boolean;
}

export interface ColumnValueOut {
    num: number | null;
    text: string | null;
}

export interface ClassDoc {
    name: string;
    attributes: AttributeDef[];
    skeleton?: Skeleton | null;
    /** The key that picks the class in the editor. */
    hotkey?: string | null;
}

export interface TaskDoc {
    key: string;
    name?: string | null;
    type: string;
    config?: Record<string, JsonValue>;
    classes: ClassDoc[];
    archived?: boolean;
    position?: number | null;
    agreement_weight?: number;
}

export interface ProjectSchemaDocument {
    version?: number;
    media?: Media | null;
    setup_type?: string | null;
    tasks: TaskDoc[];
    fields: AttributeDef[];
    columns: ColumnDoc[];
    field_weights?: Record<string, number>;
}

export interface SchemaImpact {
    kind: string;
    name: string;
    task?: string | null;
    field?: string | null;
    option?: string | null;
    affected: number;
    message: string;
}

export interface SchemaApplyResult {
    applied: boolean;
    dry_run: boolean;
    requires_confirmation: boolean;
    schema_version: number;
    document: ProjectSchemaDocument;
    impact: SchemaImpact[];
    recompute_job_id: string | null;
}

export interface SchemaUpdate {
    document: ProjectSchemaDocument;
    dry_run?: boolean;
    confirm?: boolean;
    strategy?: 'archive' | 'map';
    note?: string | null;
}

export interface SchemaVersionOut {
    version: number;
    created_at: string | null;
    created_by: number | null;
    note: string | null;
    current: boolean;
    tasks: number;
    fields: number;
    columns: number;
}

export interface ColumnCreate {
    key?: string;
    name: string;
    source: ColumnSource;
    format?: ColumnFormat | null;
    position?: number | null;
    sortable?: boolean;
    filterable?: boolean;
    show_in_grid?: boolean;
    show_in_editor?: boolean;
}

export interface TemplateInfo {
    key: string;
    name: string;
    description: string;
    media: Media;
    builtin: boolean;
    document: ProjectSchemaDocument;
    created_at: string | null;
}

export interface TemplateCreate {
    name: string;
    description?: string;
    key?: string;
    project?: string;
    document?: ProjectSchemaDocument;
}

// ------------------------------------------------------------ item responses

export interface TimestampedEvent {
    id: number;
    task: string;
    kind: 'event' | 'segment';
    label: string;
    frame: number;
    end_frame?: number | null;
    seconds?: number;
    end_seconds?: number | null;
    values: Record<string, JsonValue>;
    schema_version?: number;
    origin?: string | null;
    confidence?: number | null;
    run_id?: string | null;
}

export interface TimelineItemIn {
    task?: string | null;
    label: string;
    frame: number;
    end_frame?: number | null;
    values?: Record<string, JsonValue>;
    confidence?: number | null;
    origin?: string | null;
}

export interface ValidationIssue {
    severity: 'blocking' | 'warning';
    code: string;
    message: string;
    field?: string | null;
    task?: string | null;
    label?: string | null;
}

export interface ItemResponseOut {
    item_id: number;
    kind: 'image' | 'video';
    set_id: number;
    values: Record<string, JsonValue>;
    fields: Record<string, JsonValue>;
    events: TimestampedEvent[];
    segments: TimestampedEvent[];
    schema_version: number;
    current_schema_version: number;
    etag: string | null;
    origin: string | null;
    confidence: number | null;
    run_id: string | null;
    updated_at: string | null;
    meta: Record<string, JsonValue>;
    validation: ValidationIssue[];
}

export interface ItemResponseSave {
    values?: Record<string, JsonValue>;
    events?: TimelineItemIn[];
    segments?: TimelineItemIn[];
    schema_version?: number | null;
    origin?: string | null;
    confidence?: number | null;
    run_id?: string | null;
}

export interface ResponseValidation {
    valid: boolean;
    schema_version: number;
    issues: ValidationIssue[];
}


