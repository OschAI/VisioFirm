"""Wire contracts for prediction runs, evaluations and uncertainty ordering.

Re-exported by :mod:`visiofirm.schemas`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, JsonValue

from visiofirm.schemas import Schema

RunKind = Literal["preannotate", "detect", "track", "agent", "import", "manual"]
UncertaintyOrder = Literal["least_confident", "margin", "no_predictions_above"]


class PredictionRunOut(Schema):
    """One write of predictions: the model, its parameters, who ran it and what it produced."""

    id: str
    task: str | None = Field(default=None, description="Key of the task the run filled, when it filled one.")
    kind: RunKind
    model: str
    version: str | None = Field(
        default=None, description="Version of the model runtime that ran it, when the package is installed."
    )
    parameters: dict[str, JsonValue] = Field(default_factory=dict)
    origin: str | None = None
    created_by: int | None = None
    created_by_name: str | None = None
    created_at: datetime
    image_count: int = Field(default=0, description="Items the run wrote predictions on.")
    prediction_count: int = Field(default=0, description="Predictions the run wrote.")
    by_class: dict[str, int] = Field(default_factory=dict, description="Predictions per class label.")


class ClassMetrics(Schema):
    """One class's detection (or classification) scores."""

    label: str
    ground_truth: int = 0
    predictions: int = 0
    tp: int = 0
    fp: int = 0
    fn: int = 0
    precision: float | None = None
    recall: float | None = None
    f1: float | None = None
    ap: float | None = Field(
        default=None,
        description="Average precision at the evaluation IoU threshold (or confidence AP for classes).",
    )
    ap50: float | None = None


class ConfusionMatrix(Schema):
    """Ground-truth class by predicted class, with ``background`` for missed and spurious objects."""

    labels: list[str] = Field(
        description="The task's classes in order, any extra labels seen, then 'background'."
    )
    matrix: list[list[int]] = Field(description="Rows are ground truth, columns predictions.")


class ItemErrorCounts(Schema):
    """One image's (or video's) errors at the evaluation thresholds."""

    item_id: int | None = None
    filename: str
    tp: int = 0
    fp: int = 0
    fn: int = 0
    ground_truth: int = 0
    predictions: int = 0


class OcrLanguageMetrics(Schema):
    language: str
    ground_truth: int = 0
    matched: int = 0
    cer: float | None = None
    wer: float | None = None
    accuracy: float | None = Field(
        default=None, description="Share of ground-truth regions with an exactly matching transcription."
    )
    char_accuracy: float | None = Field(default=None, description="1 - CER.")
    word_accuracy: float | None = Field(default=None, description="1 - WER.")


class OcrMetrics(Schema):
    """OCR evaluation: region detection plus transcription error rates."""

    detection_precision: float | None = None
    detection_recall: float | None = None
    detection_f1: float | None = None
    matched: int = 0
    cer: float | None = Field(
        default=None, description="Mean character error rate over ground-truth regions; a miss counts as 1."
    )
    wer: float | None = Field(
        default=None, description="Mean word error rate over ground-truth regions; a miss counts as 1."
    )
    languages: list[OcrLanguageMetrics] = Field(default_factory=list)


class TaskEvaluation(Schema):
    """One task's evaluation against the Final set."""

    task: str
    type: str
    metric: str = Field(description="iou, oks, ocr, classification, temporal_iou or time.")
    ground_truth: int = 0
    predictions: int = 0
    matched: int = 0
    precision: float | None = None
    recall: float | None = None
    f1: float | None = None
    map50: float | None = None
    map50_95: float | None = None
    accuracy: float | None = Field(
        default=None, description="Classification: share of items whose labels match the Final set exactly."
    )
    iou_threshold: float = 0.5
    confidence_threshold: float = 0.0
    classes: list[ClassMetrics] = Field(default_factory=list)
    confusion: ConfusionMatrix
    items: list[ItemErrorCounts] = Field(default_factory=list)
    unannotated: int = Field(
        default=0,
        description="Images with predictions of the run left out: no one has annotated or approved them.",
    )
    ocr: OcrMetrics | None = None


class EvaluationResult(Schema):
    """A run evaluated per task against the Final (human) annotations."""

    run_id: str
    task: str | None = Field(default=None, description="The task key this evaluation was limited to, if any.")
    tasks: list[TaskEvaluation] = Field(default_factory=list)


class EvaluationRequest(Schema):
    task: str | None = Field(
        default=None, max_length=64, description="Evaluate only this task; all when omitted."
    )
    baseline_run_id: str | None = Field(
        default=None, description="Also evaluate this run and return it side by side."
    )
    iou_threshold: float = Field(default=0.5, ge=0.05, le=0.95)
    confidence_threshold: float = Field(default=0.0, ge=0.0, le=1.0)


class EvaluationOut(Schema):
    """A stored evaluation of one run (and optionally a baseline run)."""

    id: int
    project: str
    run_id: str
    baseline_run_id: str | None = None
    task: str | None = None
    parameters: dict[str, JsonValue] = Field(default_factory=dict)
    created_by: int | None = None
    created_by_name: str | None = None
    created_at: datetime
    result: EvaluationResult
    baseline: EvaluationResult | None = None


class UncertainImageOut(Schema):
    """One image in the uncertainty ordering."""

    image_id: int
    filename: str
    predictions: int = 0
    max_confidence: float | None = None
    margin: float | None = None
    above_threshold: bool = False


class UncertaintyOut(Schema):
    order: UncertaintyOrder
    threshold: float
    run_id: str | None = None
    items: list[UncertainImageOut] = Field(default_factory=list)
