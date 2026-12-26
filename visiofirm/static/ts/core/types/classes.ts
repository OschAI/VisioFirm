/** Classes, keypoint templates, tasks and what a task can be. */
import type { Media } from './base.js';
import type { AttributeDef } from './fields.js';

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

/** Why the person may not change the class list, and whether they can ask for a change. */
export interface ClassLock {
    reason: string;
    can_ask: boolean;
    /** Who decides, in words: "the project's owners". */
    decided_by: string;
}

/** A change of a locked class list, as it is asked for. A colour is the same in every task. */
export type AskedChange = { task?: string | null } & (
    | { action: 'add' | 'reorder'; classes: string[] }
    | { action: 'rename'; from: string; to: string }
    | { action: 'merge'; sources: string[]; target: string }
    | { action: 'delete'; name: string; delete_annotations?: boolean }
    | { action: 'recolour'; name: string; stroke_color?: string | null; fill_color?: string | null }
);
