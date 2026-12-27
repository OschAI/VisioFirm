/** The images of a project, how they are listed, and what is done to many at once. */
import type { JsonValue } from './base.js';
import type { FilterGroup } from './filters.js';
import type { ColumnValueOut } from './schema.js';
import type { SetAnnotator } from './sets.js';
import type { QueueKind, Stage, TaskHolder } from './workflow.js';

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
    /** The final answers to the project's item fields. */
    fields?: Record<string, JsonValue>;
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
    /** Structured filter tree (class, attribute, tag, annotator, col, ... AND/OR groups). */
    filter?: FilterGroup;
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
    unannotated?: boolean;
}

/** How many images an export holds, and how many it leaves out as nobody annotated them. */
export interface ExportContents {
    images: number;
    annotated: number;
    /** Approved or done with nothing on them. */
    empty: number;
    unannotated: number;
    left_out: number;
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
