/** Annotations, on the wire and on the canvas. */
import type { Point } from './base.js';
import type { TextMeta } from './ocr.js';
import type { Box3D } from './scenes.js';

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

/** One keypoint: [x, y, v], v = 0 not labelled, 1 occluded, 2 visible. */
export type Keypoint = [number, number, 0 | 1 | 2];

/** As it crosses the wire: geometry as a bbox tuple and/or flat polygon rings. */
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
    /** In Compare, its place among shapes that lie on one another: they share the outline, dash by dash. */
    stripe?: { at: number; of: number };
    /** Key of the task it answers; unset until filed (see `claim` in editor/state/task.ts). */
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
 * reach the server -- `toServer` in api/wire.ts drops them.
 */
export interface DraftAnnotation extends Annotation {
    origX?: number;
    origY?: number;
}

export interface AnnotationPage {
    annotations: Annotation[];
    preannotations: Annotation[];
    reviewed: boolean;
    /** The final annotation's fingerprint, for If-Match; none for a pass or a comparison. */
    etag?: string | null;
}
