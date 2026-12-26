/** What the server embeds in the page. */
import type { Media } from './base.js';
import type { ProjectTask } from './classes.js';
import type { AttributeType } from './fields.js';
import type { FilterOp } from './filters.js';

/** The per-page configuration the server embeds in `#app-config`. */
export interface AppConfig {
    /** Its folder, which addresses and the API name it by. */
    projectName: string;
    /** What the project is called, as people read it. */
    projectTitle: string;
    /** Several people may annotate each image on their own: the editor shows their tabs. */
    annotationSets?: boolean;
    /** The operators a filter on an item field takes, by the field's type. */
    fieldOperators?: Record<AttributeType, FilterOp[]>;
    /** What every task of an image project can be exported to, and VisioFirm's own formats. */
    exportFormats?: string[];
    /** The signed-in person may change the project, so start a pass of their own. */
    canWrite?: boolean;
    /** The person may change its classes and write its labelling guide. */
    canAdminister?: boolean;
    /** The person may change its settings, and set splits. */
    canConfigure?: boolean;
    /** The person may add and delete images, videos and scenes. */
    canImport?: boolean;
    /** The person may take the dataset, or files in bulk, out. */
    canExport?: boolean;
    /** The person may do what takes a reviewer: accept suggestions, hand out work, reject on several images at once. */
    canDecide?: boolean;
    /** The person may set images to Done: a reviewer, or anyone where none are reviewed. */
    canFinish?: boolean;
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
