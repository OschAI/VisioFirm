/** Each person's own annotation of an image, and how they compare. */
import type { Annotation } from './annotations.js';
import type { JsonValue } from './base.js';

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
    /** What most participants answered; null when no answer has a majority. */
    merged: JsonValue;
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
