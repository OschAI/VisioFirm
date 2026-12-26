/** Projects, their numbers and their labelling guide. */
import type { Role } from './organisations.js';
import type { RejectedFile } from './uploads.js';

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

/** `visiofirm.schemas.GuideOut`. */
export interface Guide {
    guide: string;
    version: number | null;
    updated_at: string | null;
    updated_by: string | null;
    acknowledged: boolean;
    acknowledged_at: string | null;
    /** They must read this version before they annotate. */
    required: boolean;
    /** The latest version they read. */
    acknowledged_version: number | null;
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
