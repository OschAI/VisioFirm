import type { AttributeDef } from './fields.js';

/** Uploaded files, and what an import made of them. */

/** A file the server (or the browser, before sending) refused, and why. */
export interface RejectedFile {
    filename: string;
    reason: string;
    /** The project already has a file with this name, and keeps it. */
    taken?: boolean;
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

/** A class of an upload's annotation files, with attributes that take the values it has there. */
export interface FoundClass {
    name: string;
    attributes: AttributeDef[];
}

export interface AnnotationFileSummary {
    coco_files: string[];
    yolo_files: string[];
    annotated_images: number;
    class_mapping: Record<string, string | null>;
    /** Every class that the files list, in their order. */
    classes: FoundClass[];
    ignored_files: IgnoredAnnotationFile[];
}

export interface ImportResult {
    new_images: number;
    new_videos: number;
    annotated_images: number;
    rejected: RejectedFile[];
    converting_scenes: number;
    /** What to do if the file of a taken name was lost. */
    advice?: string | null;
}
