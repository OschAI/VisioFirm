/** The team's work on an image: stages, queues, assignments, flags and comments. */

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
