/** Model runs, their evaluation, and which images are least certain. */
import type { JsonValue } from './base.js';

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
    /** Measured images, or videos, without a suggestion of the run; null in an evaluation from before this was counted. */
    without_predictions: number | null;
    ocr: OcrMetrics | null;
}

export interface EvaluationResult {
    run_id: string;
    /** The way it was measured: figures of two ways are not to be compared. */
    method: number;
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
    /** Measured in another way than evaluations are now. */
    outdated: boolean;
    /** What an outdated one measured is still stored. */
    repeatable: boolean;
}

export interface EvaluationRequest {
    task?: string | null;
    baseline_run_id?: string | null;
    iou_threshold?: number;
    confidence_threshold?: number;
}
