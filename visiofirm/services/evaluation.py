"""Evaluating a prediction run against the Final (human) annotations.

Each task is measured the way its annotation type can be measured: boxes,
polygons and 3D boxes by IoU, keypoints by OKS, video events by frame and
segments by temporal IoU, image classes by label sets, and OCR text regions
both as detections and by CER and WER (per language too). For every object
task the result includes per-class precision, recall, F1, AP, mAP@0.5 and
mAP@0.5:.95, a confusion matrix with a background row and column, and per-item
TP/FP/FN counts. Evaluations are stored as JSON so they read back unchanged.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean
from typing import Any

import numpy as np
from pydantic import JsonValue
from scipy.optimize import linear_sum_assignment
from sqlalchemy import Connection, or_, select

from visiofirm.actor import current as current_actor
from visiofirm.annotypes import get_type
from visiofirm.db.engine import connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import (
    _now,
    annotation,
    evaluation,
    image,
    prediction_run,
    project_class,
    project_task,
    run_prediction,
    timeline_item,
    users,
    video,
)
from visiofirm.domain import Annotation, AnnotationKind, Mask
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas import (
    ClassMetrics,
    ConfusionMatrix,
    EvaluationOut,
    EvaluationRequest,
    EvaluationResult,
    ItemErrorCounts,
    OcrLanguageMetrics,
    OcrMetrics,
    TaskEvaluation,
)
from visiofirm.services import runs
from visiofirm.services.agreement import cer as text_cer
from visiofirm.services.agreement import iou as agreement_iou
from visiofirm.services.agreement import wer as text_wer

THRESHOLDS: tuple[float, ...] = tuple(round(0.5 + 0.05 * i, 2) for i in range(10))
BACKGROUND = "background"


# ------------------------------------------------------------------ matching
def _mask_bool(mask: Mask) -> np.ndarray:
    flat = np.zeros(mask.height * mask.width, dtype=bool)
    position = 0
    for index, run in enumerate(mask.counts):
        if index % 2:
            flat[position : position + run] = True
        position += run
    return flat.reshape((mask.width, mask.height)).T


def _aabb_iou(left: Any, right: Any) -> float:
    """Overlap of the axis-aligned bounds of two oriented 3D boxes."""

    def bounds(box: Any) -> tuple[float, float, float, float, float, float]:
        corners = box.corners()
        xs = [point[0] for point in corners]
        ys = [point[1] for point in corners]
        zs = [point[2] for point in corners]
        return min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)

    lx0, lx1, ly0, ly1, lz0, lz1 = bounds(left)
    rx0, rx1, ry0, ry1, rz0, rz1 = bounds(right)
    overlap = (
        max(0.0, min(lx1, rx1) - max(lx0, rx0))
        * max(0.0, min(ly1, ry1) - max(ly0, ry0))
        * max(0.0, min(lz1, rz1) - max(lz0, rz0))
    )
    if overlap <= 0:
        return 0.0
    union = (lx1 - lx0) * (ly1 - ly0) * (lz1 - lz0) + (rx1 - rx0) * (ry1 - ry0) * (rz1 - rz0) - overlap
    return overlap / union if union > 0 else 0.0


def _overlap(left: Annotation, right: Annotation) -> float:
    if left.kind is AnnotationKind.BOX3D or right.kind is AnnotationKind.BOX3D:
        if left.kind is not AnnotationKind.BOX3D or right.kind is not AnnotationKind.BOX3D:
            return 0.0
        if left.box is not None and right.box is not None:
            return left.box.iou(right.box)
        if left.box3d is None or right.box3d is None:
            return 0.0
        return _aabb_iou(left.box3d, right.box3d)
    if left.kind is AnnotationKind.MASK or right.kind is AnnotationKind.MASK:
        if left.kind is not AnnotationKind.MASK or right.kind is not AnnotationKind.MASK:
            return 0.0
        if left.mask is None or right.mask is None:
            return 0.0
        if (left.mask.height, left.mask.width) != (right.mask.height, right.mask.width):
            return 0.0
        a, b = _mask_bool(left.mask), _mask_bool(right.mask)
        union = int(np.logical_or(a, b).sum())
        return float(np.logical_and(a, b).sum() / union) if union else 0.0
    return agreement_iou(left, right)


@dataclass(frozen=True, slots=True)
class _Timed:
    label: str
    confidence: float | None
    frame: int
    end_frame: int | None = None


def _timed_overlap(kind_name: str) -> Callable[[_Timed, _Timed], float]:
    if kind_name == "event":
        return lambda a, b: 1.0 if a.frame == b.frame else 0.0

    def temporal(a: _Timed, b: _Timed) -> float:
        a0, a1 = float(a.frame), float(a.end_frame if a.end_frame is not None else a.frame)
        b0, b1 = float(b.frame), float(b.end_frame if b.end_frame is not None else b.frame)
        overlap = max(0.0, min(a1, b1) - max(a0, b0))
        union = max(a1, b1) - min(a0, b0)
        return overlap / union if union > 0 else 0.0

    return temporal


@dataclass(frozen=True, slots=True)
class _Item:
    item_id: int | None
    filename: str
    ground_truth: Sequence[Any]
    predictions: Sequence[Any]


def _match(
    gts: Sequence[Any],
    preds: Sequence[Any],
    score: Callable[[Any, Any], float],
    threshold: float,
) -> list[tuple[int, int, float]]:
    if not gts or not preds:
        return []
    matrix = np.array([[score(g, p) for p in preds] for g in gts], dtype=float)
    rows, cols = linear_sum_assignment(matrix, maximize=True)
    return [
        (int(i), int(j), float(matrix[i, j]))
        for i, j in zip(rows, cols, strict=True)
        if matrix[i, j] >= threshold
    ]


# ------------------------------------------------------------------ metrics
def _prf(tp: int, fp: int, fn: int) -> tuple[float | None, float | None, float | None]:
    precision = tp / (tp + fp) if tp + fp > 0 else None
    recall = tp / (tp + fn) if tp + fn > 0 else None
    denom = 2 * tp + fp + fn
    f1 = 2 * tp / denom if denom > 0 else None
    return (
        round(precision, 4) if precision is not None else None,
        round(recall, 4) if recall is not None else None,
        round(f1, 4) if f1 is not None else None,
    )


def _average_precision(records: Sequence[tuple[float, bool, int]], n_gt: int) -> float | None:
    """All-point interpolated average precision, like COCO's, from ranked predictions."""
    if n_gt <= 0:
        return None
    if not records:
        return 0.0
    ordered = sorted(records, key=lambda item: (-item[0], item[2]))
    tp = np.cumsum([1 if item[1] else 0 for item in ordered], dtype=float)
    fp = np.cumsum([0 if item[1] else 1 for item in ordered], dtype=float)
    recall = tp / n_gt
    precision = tp / np.maximum(tp + fp, 1.0)
    mrec = np.concatenate(([0.0], recall, [1.0]))
    mpre = np.concatenate(([0.0], precision, [0.0]))
    for index in range(mpre.size - 1, 0, -1):
        mpre[index - 1] = max(mpre[index - 1], mpre[index])
    changes = np.where(mrec[1:] != mrec[:-1])[0]
    return float(np.sum((mrec[changes + 1] - mrec[changes]) * mpre[changes + 1]))


def _labels_for(classes: Sequence[str], items: Sequence[_Item]) -> list[str]:
    seen: list[str] = list(dict.fromkeys(classes))
    extra: set[str] = set()
    for item in items:
        for group in (item.ground_truth, item.predictions):
            for entry in group:
                if entry.label not in seen:
                    extra.add(entry.label)
    return [*seen, *sorted(extra)]


def _visible_predictions(item: _Item, confidence_threshold: float) -> list[Any]:
    return [
        p
        for p in item.predictions
        if p.confidence is not None and float(p.confidence) >= confidence_threshold
    ]


def _detection_task(
    task: str,
    type_key: str,
    classes: Sequence[str],
    items: Sequence[_Item],
    overlap: Callable[[Any, Any], float],
    *,
    metric: str,
    iou_threshold: float,
    confidence_threshold: float,
    include_ocr: bool,
) -> TaskEvaluation:
    labels = _labels_for(classes, items)
    visible = [_visible_predictions(item, confidence_threshold) for item in items]
    n_gt_label = {label: 0 for label in labels}
    n_pred_label = {label: 0 for label in labels}
    for item, preds in zip(items, visible, strict=True):
        for gt in item.ground_truth:
            n_gt_label[gt.label] = n_gt_label.get(gt.label, 0) + 1
        for pred in preds:
            n_pred_label[pred.label] = n_pred_label.get(pred.label, 0) + 1

    # Per-class TP/FP/FN at the evaluation threshold.
    tp_by: dict[str, int] = {label: 0 for label in labels}
    fp_by: dict[str, int] = {label: 0 for label in labels}
    fn_by: dict[str, int] = {label: 0 for label in labels}
    item_counts: list[ItemErrorCounts] = []
    for item, preds in zip(items, visible, strict=True):
        tp_item = 0
        for label in labels:
            gts = [g for g in item.ground_truth if g.label == label]
            matches = [p for p in preds if p.label == label]
            pairs = _match(gts, matches, overlap, iou_threshold)
            tp = len(pairs)
            fp = len(matches) - tp
            fn = len(gts) - tp
            tp_by[label] += tp
            fp_by[label] += fp
            fn_by[label] += fn
            tp_item += tp
        total_gt = len(item.ground_truth)
        total_pred = len(preds)
        if total_gt or total_pred:
            item_counts.append(
                ItemErrorCounts(
                    item_id=item.item_id,
                    filename=item.filename,
                    tp=tp_item,
                    fp=total_pred - tp_item,
                    fn=total_gt - tp_item,
                    ground_truth=total_gt,
                    predictions=total_pred,
                )
            )

    # Average precision at each threshold: rank every prediction by confidence,
    # within its class, against that class's ground truths.
    grid = list(THRESHOLDS)
    if not any(abs(t - iou_threshold) < 1e-9 for t in grid):
        grid.append(iou_threshold)
    ap_at: dict[float, dict[str, float | None]] = {t: {} for t in grid}
    for threshold in grid:
        records: dict[str, list[tuple[float, bool, int]]] = {label: [] for label in labels}
        seq = 0
        for item, preds in zip(items, visible, strict=True):
            for label in labels:
                gts = [g for g in item.ground_truth if g.label == label]
                cls_preds = [p for p in preds if p.label == label]
                pairs = _match(gts, cls_preds, overlap, threshold)
                matched = {j: True for _i, j, _score in pairs}
                for index, pred in enumerate(cls_preds):
                    records[label].append((float(pred.confidence or 0.0), matched.get(index, False), seq))
                    seq += 1
        for label in labels:
            ap_at[threshold][label] = _average_precision(records[label], n_gt_label[label])

    class_metrics: list[ClassMetrics] = []
    for label in labels:
        tp, fp, fn = tp_by[label], fp_by[label], fn_by[label]
        precision, recall, f1 = _prf(tp, fp, fn)
        class_metrics.append(
            ClassMetrics(
                label=label,
                ground_truth=n_gt_label[label],
                predictions=n_pred_label[label],
                tp=tp,
                fp=fp,
                fn=fn,
                precision=precision,
                recall=recall,
                f1=f1,
                ap=_round(ap_at.get(iou_threshold, {}).get(label)),
                ap50=_round(ap_at.get(0.5, {}).get(label)),
            )
        )

    def mean_ap(threshold: float) -> float | None:
        values = [
            ap_at[threshold][label]
            for label in labels
            if n_gt_label[label] > 0 and ap_at[threshold][label] is not None
        ]
        return round(fmean(values), 4) if values else None

    map50 = mean_ap(0.5)
    per_threshold = [mean_ap(t) for t in THRESHOLDS]
    present = [value for value in per_threshold if value is not None]
    map50_95 = round(fmean(present), 4) if present else None

    # Confusion matrix: class-agnostic matching at the evaluation threshold.
    matrix_labels = [*labels, BACKGROUND]
    index_of = {label: index for index, label in enumerate(matrix_labels)}
    matrix = [[0 for _ in matrix_labels] for _ in matrix_labels]
    for item, preds in zip(items, visible, strict=True):
        pairs = _match(item.ground_truth, preds, overlap, iou_threshold)
        matched_gt = {i for i, _j, _score in pairs}
        matched_pred = {j for _i, j, _score in pairs}
        for i, j, _score in pairs:
            matrix[index_of[item.ground_truth[i].label]][index_of[preds[j].label]] += 1
        for i, gt in enumerate(item.ground_truth):
            if i not in matched_gt:
                matrix[index_of[gt.label]][index_of[BACKGROUND]] += 1
        for j, pred in enumerate(preds):
            if j not in matched_pred:
                matrix[index_of[BACKGROUND]][index_of[pred.label]] += 1

    total_gt = sum(n_gt_label.values())
    total_pred = sum(n_pred_label.values())
    tp_total = sum(tp_by.values())
    precision, recall, f1 = _prf(tp_total, total_pred - tp_total, total_gt - tp_total)
    ocr = _ocr_metrics(items, visible, overlap, iou_threshold) if include_ocr else None
    return TaskEvaluation(
        task=task,
        type=type_key,
        metric=metric,
        ground_truth=total_gt,
        predictions=total_pred,
        matched=tp_total,
        precision=precision,
        recall=recall,
        f1=f1,
        map50=map50,
        map50_95=map50_95,
        iou_threshold=iou_threshold,
        confidence_threshold=confidence_threshold,
        classes=class_metrics,
        confusion=ConfusionMatrix(labels=matrix_labels, matrix=matrix),
        items=sorted(item_counts, key=lambda item: (item.filename, item.item_id or 0)),
        ocr=ocr,
    )


def _round(value: float | None) -> float | None:
    return round(value, 4) if value is not None else None


def _normalise_text(text: str) -> str:
    return " ".join(text.split())


def _ocr_metrics(
    items: Sequence[_Item],
    visible: Sequence[Sequence[Any]],
    overlap: Callable[[Any, Any], float],
    threshold: float,
) -> OcrMetrics:
    matched_pairs = 0
    total_gt = 0
    total_pred = 0
    overall: list[tuple[float, float, bool]] = []
    per_language: dict[str, list[tuple[float, float, bool, bool]]] = {}
    for item, preds in zip(items, visible, strict=True):
        total_gt += len(item.ground_truth)
        total_pred += len(preds)
        pairs = _match(item.ground_truth, preds, overlap, threshold)
        matched_pairs += len(pairs)
        matched_by_gt = {i: j for i, j, _score in pairs}
        for index, gt in enumerate(item.ground_truth):
            language = str(gt.meta.get("language") or "en")
            if index in matched_by_gt:
                pred = preds[matched_by_gt[index]]
                reference, hypothesis = gt.text or "", pred.text or ""
                error_c = float(text_cer(reference, hypothesis))
                error_w = float(text_wer(reference, hypothesis))
                exact = _normalise_text(reference) == _normalise_text(hypothesis)
            else:
                error_c = error_w = 1.0
                exact = False
            overall.append((error_c, error_w, exact))
            per_language.setdefault(language, []).append((error_c, error_w, exact, index in matched_by_gt))
    precision, recall, f1 = _prf(matched_pairs, total_pred - matched_pairs, total_gt - matched_pairs)
    languages = [
        OcrLanguageMetrics(
            language=language,
            ground_truth=len(rows),
            matched=sum(1 for row in rows if row[3]),
            cer=round(fmean(row[0] for row in rows), 4),
            wer=round(fmean(row[1] for row in rows), 4),
            accuracy=round(sum(1 for row in rows if row[2]) / len(rows), 4),
            char_accuracy=round(1.0 - fmean(row[0] for row in rows), 4),
            word_accuracy=round(1.0 - fmean(row[1] for row in rows), 4),
        )
        for language, rows in sorted(per_language.items())
    ]
    return OcrMetrics(
        detection_precision=precision,
        detection_recall=recall,
        detection_f1=f1,
        matched=matched_pairs,
        cer=round(fmean(row[0] for row in overall), 4) if overall else None,
        wer=round(fmean(row[1] for row in overall), 4) if overall else None,
        languages=languages,
    )


def _classification_task(
    task: str,
    type_key: str,
    classes: Sequence[str],
    items: Sequence[_Item],
    *,
    confidence_threshold: float,
) -> TaskEvaluation:
    labels = _labels_for(classes, items)
    label_order = {label: index for index, label in enumerate(labels)}
    gt_sets: list[set[str]] = []
    pred_maps: list[dict[str, float]] = []
    for item in items:
        gt_sets.append({entry.label for entry in item.ground_truth})
        chosen: dict[str, float] = {}
        for pred in _visible_predictions(item, confidence_threshold):
            chosen[pred.label] = max(chosen.get(pred.label, 0.0), float(pred.confidence or 0.0))
        pred_maps.append(chosen)

    tp_by = {label: 0 for label in labels}
    fp_by = {label: 0 for label in labels}
    fn_by = {label: 0 for label in labels}
    gt_by = {label: 0 for label in labels}
    pred_by = {label: 0 for label in labels}
    records: dict[str, list[tuple[float, bool, int]]] = {label: [] for label in labels}
    item_counts: list[ItemErrorCounts] = []
    exact_total = 0
    evaluated = 0
    matrix_labels = [*labels, BACKGROUND]
    index_of = {label: index for index, label in enumerate(matrix_labels)}
    matrix = [[0 for _ in matrix_labels] for _ in matrix_labels]
    seq = 0
    for item, gt_set, pred_map in zip(items, gt_sets, pred_maps, strict=True):
        pred_set = set(pred_map)
        if gt_set or pred_set:
            evaluated += 1
            if gt_set == pred_set:
                exact_total += 1
            item_counts.append(
                ItemErrorCounts(
                    item_id=item.item_id,
                    filename=item.filename,
                    tp=len(gt_set & pred_set),
                    fp=len(pred_set - gt_set),
                    fn=len(gt_set - pred_set),
                    ground_truth=len(gt_set),
                    predictions=len(pred_set),
                )
            )
        for label in labels:
            in_gt = label in gt_set
            in_pred = label in pred_set
            if in_gt:
                gt_by[label] += 1
            if in_pred:
                pred_by[label] += 1
                records[label].append((pred_map[label], in_gt, seq))
                seq += 1
            if in_gt and in_pred:
                tp_by[label] += 1
            elif in_pred:
                fp_by[label] += 1
            elif in_gt:
                fn_by[label] += 1
        top_pred = (
            max(pred_map, key=lambda label: (pred_map[label], -label_order.get(label, 999)))
            if pred_map
            else None
        )
        if gt_set:
            for label in sorted(gt_set):
                matrix[index_of[label]][index_of[top_pred if top_pred is not None else BACKGROUND]] += 1
        elif top_pred is not None:
            matrix[index_of[BACKGROUND]][index_of[top_pred]] += 1

    class_metrics: list[ClassMetrics] = []
    for label in labels:
        tp, fp, fn = tp_by[label], fp_by[label], fn_by[label]
        precision, recall, f1 = _prf(tp, fp, fn)
        ap = _average_precision(records[label], gt_by[label])
        class_metrics.append(
            ClassMetrics(
                label=label,
                ground_truth=gt_by[label],
                predictions=pred_by[label],
                tp=tp,
                fp=fp,
                fn=fn,
                precision=precision,
                recall=recall,
                f1=f1,
                ap=_round(ap),
                ap50=_round(ap),
            )
        )
    aps = [metric.ap for metric in class_metrics if metric.ground_truth > 0 and metric.ap is not None]
    map50 = round(fmean(aps), 4) if aps else None
    total_tp = sum(tp_by.values())
    total_gt = sum(gt_by.values())
    total_pred = sum(pred_by.values())
    precision, recall, f1 = _prf(total_tp, total_pred - total_tp, total_gt - total_tp)
    return TaskEvaluation(
        task=task,
        type=type_key,
        metric="classification",
        ground_truth=total_gt,
        predictions=total_pred,
        matched=total_tp,
        precision=precision,
        recall=recall,
        f1=f1,
        map50=map50,
        map50_95=None,
        accuracy=round(exact_total / evaluated, 4) if evaluated else None,
        iou_threshold=0.5,
        confidence_threshold=confidence_threshold,
        classes=class_metrics,
        confusion=ConfusionMatrix(labels=matrix_labels, matrix=matrix),
        items=sorted(item_counts, key=lambda item: (item.filename, item.item_id or 0)),
    )


# ------------------------------------------------------------------ loading
@dataclass(frozen=True, slots=True)
class _TaskInfo:
    task_id: int
    key: str
    type_key: str
    classes: tuple[str, ...]


def _tasks_conn(conn: Connection, project_id: int) -> list[_TaskInfo]:
    rows = (
        conn.execute(
            select(
                project_task.c.id,
                project_task.c.key,
                project_task.c.type_key,
                project_class.c.name,
            )
            .select_from(project_task.outerjoin(project_class, project_class.c.task_id == project_task.c.id))
            .where(project_task.c.project_id == project_id, project_task.c.archived_at.is_(None))
            .order_by(
                project_task.c.position,
                project_task.c.id,
                project_class.c.position,
                project_class.c.id,
            )
        )
        .mappings()
        .all()
    )
    found: dict[int, _TaskInfo] = {}
    classes: dict[int, list[str]] = {}
    for row in rows:
        found.setdefault(row["id"], _TaskInfo(row["id"], row["key"], row["type_key"], ()))
        if row["name"] is not None:
            classes.setdefault(row["id"], []).append(row["name"])
    return [
        _TaskInfo(info.task_id, info.key, info.type_key, tuple(classes.get(info.task_id, ())))
        for info in found.values()
    ]


def _annotations_conn(
    conn: Connection, project_id: int, task_id: int, run_id: str
) -> tuple[dict[int, tuple[str, list[Annotation], list[Annotation]]], int]:
    """Each image's Final annotations and what the run wrote there, and how many images were left out.

    An image a person has neither annotated nor approved has no Final set to
    measure against, so the run's predictions on it are not counted.
    """
    grouped: dict[int, tuple[str, list[Annotation], list[Annotation]]] = {}
    approved: set[int] = set()
    written = select(run_prediction, image.c.path, image.c.reviewed_at).where(
        run_prediction.c.task_id == task_id, run_prediction.c.run_id == run_id
    )
    final = select(annotation, image.c.path, image.c.reviewed_at).where(
        annotation.c.task_id == task_id, annotation.c.confidence.is_(None)
    )
    for side, statement, table in ((1, final, annotation), (2, written, run_prediction)):
        rows = conn.execute(
            statement.join(image, image.c.id == table.c.image_id)
            .where(image.c.project_id == project_id)
            .order_by(table.c.id)
        ).mappings()
        for row in rows:
            entry = grouped.setdefault(row["image_id"], (Path(row["path"]).name, [], []))
            entry[side].append(Annotation.from_row(row))
            if row["reviewed_at"] is not None:
                approved.add(row["image_id"])
    measured = {key: value for key, value in grouped.items() if value[1] or key in approved}
    return measured, len(grouped) - len(measured)


def _timeline_conn(
    conn: Connection, project_id: int, task_id: int, run_id: str
) -> dict[int, tuple[str, list[_Timed], list[_Timed]]]:
    rows = (
        conn.execute(
            select(timeline_item, video.c.path)
            .join(video, video.c.id == timeline_item.c.video_id)
            .where(
                video.c.project_id == project_id,
                timeline_item.c.task_id == task_id,
                or_(timeline_item.c.confidence.is_(None), timeline_item.c.run_id == run_id),
            )
            .order_by(timeline_item.c.id)
        )
        .mappings()
        .all()
    )
    grouped: dict[int, tuple[str, list[_Timed], list[_Timed]]] = {}
    for row in rows:
        entry = grouped.setdefault(row["video_id"], (Path(row["path"]).name, [], []))
        timed = _Timed(
            label=row["label"],
            confidence=row["confidence"],
            frame=int(row["frame"]),
            end_frame=row["end_frame"],
        )
        if timed.confidence is None:
            entry[1].append(timed)
        elif row["run_id"] == run_id:
            entry[2].append(timed)
    return {key: value for key, value in grouped.items() if value[1] or value[2]}


def compute(
    repo: ProjectRepository,
    run_id: str,
    *,
    task: str | None = None,
    iou_threshold: float = 0.5,
    confidence_threshold: float = 0.0,
) -> EvaluationResult:
    """Evaluate ``run_id`` against the Final annotations, per task."""
    with connection() as conn:
        run_row = conn.execute(
            select(prediction_run.c.id).where(
                prediction_run.c.id == run_id, prediction_run.c.project_id == repo.project_id
            )
        ).first()
        if run_row is None:
            raise NotFound("Prediction run not found", run_id=run_id)
        tasks = _tasks_conn(conn, repo.project_id)
        if task is not None:
            keys = {info.key for info in tasks}
            if task not in keys:
                raise ValidationFailed("Not a task of this project", task=task, tasks=sorted(keys))
            tasks = [info for info in tasks if info.key == task]
        results: list[TaskEvaluation] = []
        for info in tasks:
            kind = get_type(info.type_key)
            if kind.scope == "timeline":
                grouped = _timeline_conn(conn, repo.project_id, info.task_id, run_id)
                items = [
                    _Item(item_id, filename, gts, preds)
                    for item_id, (filename, gts, preds) in sorted(grouped.items())
                ]
                overlap = _timed_overlap(kind.key)
                metric = kind.agreement.name if kind.agreement is not None else kind.key
                results.append(
                    _detection_task(
                        info.key,
                        info.type_key,
                        info.classes,
                        items,
                        overlap,  # type: ignore[arg-type]
                        metric=metric,
                        iou_threshold=iou_threshold,
                        confidence_threshold=confidence_threshold,
                        include_ocr=False,
                    )
                )
                continue
            grouped, left_out = _annotations_conn(conn, repo.project_id, info.task_id, run_id)
            items = [
                _Item(item_id, filename, gts, preds)
                for item_id, (filename, gts, preds) in sorted(grouped.items())
            ]
            if kind.scope == "item":
                results.append(
                    _classification_task(
                        info.key,
                        info.type_key,
                        info.classes,
                        items,
                        confidence_threshold=confidence_threshold,
                    ).model_copy(update={"unannotated": left_out})
                )
                continue
            is_ocr = info.type_key == "text_region"
            metric = "ocr" if is_ocr else (kind.agreement.name if kind.agreement is not None else "iou")
            results.append(
                _detection_task(
                    info.key,
                    info.type_key,
                    info.classes,
                    items,
                    _overlap,
                    metric=metric,
                    iou_threshold=iou_threshold,
                    confidence_threshold=confidence_threshold,
                    include_ocr=is_ocr,
                ).model_copy(update={"unannotated": left_out})
            )
    return EvaluationResult(run_id=run_id, task=task, tasks=results)


# ------------------------------------------------------------------ storage
def _out(row: Mapping[str, Any]) -> EvaluationOut:
    from visiofirm.db.tables import as_utc

    first, last = row.get("first_name"), row.get("last_name")
    creator = f"{first} {last}".strip() if first or last else None
    result = EvaluationResult.model_validate(json.loads(row["result"]))
    baseline = (
        EvaluationResult.model_validate(json.loads(row["baseline_result"]))
        if row["baseline_result"]
        else None
    )
    return EvaluationOut(
        id=row["id"],
        project=row["project_folder"],
        run_id=row["run_id"],
        baseline_run_id=row["baseline_run_id"],
        task=row["task_key"],
        parameters=json.loads(row["parameters"] or "{}"),
        created_by=row["created_by"],
        created_by_name=creator,
        created_at=as_utc(row["created_at"]),
        result=result,
        baseline=baseline,
    )


_EVAL_SELECT = (
    select(
        evaluation,
        users.c.first_name,
        users.c.last_name,
        project_task.c.key.label("task_key"),
    )
    .outerjoin(users, users.c.id == evaluation.c.created_by)
    .outerjoin(project_task, project_task.c.id == evaluation.c.task_id)
)


def evaluate_and_store(
    repo: ProjectRepository,
    run_id: str,
    body: EvaluationRequest,
    *,
    user_id: int | None,
) -> EvaluationOut:
    runs.require_run(repo, run_id)
    if body.baseline_run_id is not None:
        if body.baseline_run_id == run_id:
            raise ValidationFailed("A run cannot be its own baseline", run_id=run_id)
        runs.require_run(repo, body.baseline_run_id)
    params: dict[str, JsonValue] = {
        "task": body.task,
        "iou_threshold": body.iou_threshold,
        "confidence_threshold": body.confidence_threshold,
        "baseline_run_id": body.baseline_run_id,
    }
    result = compute(
        repo,
        run_id,
        task=body.task,
        iou_threshold=body.iou_threshold,
        confidence_threshold=body.confidence_threshold,
    )
    baseline = (
        compute(
            repo,
            body.baseline_run_id,
            task=body.task,
            iou_threshold=body.iou_threshold,
            confidence_threshold=body.confidence_threshold,
        )
        if body.baseline_run_id is not None
        else None
    )
    task_id = None
    if body.task is not None:
        task_id = repo.task_named(body.task).task_id
    creator = user_id if user_id is not None else current_actor().user_id
    with transaction() as conn:
        made = conn.execute(
            evaluation.insert().values(
                project_id=repo.project_id,
                run_id=run_id,
                baseline_run_id=body.baseline_run_id,
                task_id=task_id,
                parameters=json.dumps(params, sort_keys=True),
                result=result.model_dump_json(),
                baseline_result=baseline.model_dump_json() if baseline is not None else None,
                created_by=creator,
                created_at=_now(),
            )
        ).inserted_primary_key[0]
        row = conn.execute(_EVAL_SELECT.where(evaluation.c.id == made)).mappings().one()
    return _out({**row, "project_folder": repo.folder})


def get_evaluation(repo: ProjectRepository, evaluation_id: int) -> EvaluationOut:
    with connection() as conn:
        row = (
            conn.execute(
                _EVAL_SELECT.where(
                    evaluation.c.id == evaluation_id, evaluation.c.project_id == repo.project_id
                )
            )
            .mappings()
            .first()
        )
    if row is None:
        raise NotFound("Evaluation not found", evaluation_id=evaluation_id)
    return _out({**row, "project_folder": repo.folder})


def list_evaluations(
    repo: ProjectRepository,
    *,
    run_id: str | None = None,
    limit: int = 50,
) -> list[EvaluationOut]:
    statement = _EVAL_SELECT.where(evaluation.c.project_id == repo.project_id)
    if run_id is not None:
        statement = statement.where(evaluation.c.run_id == run_id)
    statement = statement.order_by(evaluation.c.created_at.desc(), evaluation.c.id.desc()).limit(
        max(1, min(int(limit), 200))
    )
    with connection() as conn:
        rows = conn.execute(statement).mappings().all()
    return [_out({**row, "project_folder": repo.folder}) for row in rows]
