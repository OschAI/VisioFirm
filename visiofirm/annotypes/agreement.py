"""How alike two annotations are, two values of a field, and two people's annotations of one item, 0 to 1.

Each annotation type names its own score from here (IoU, OKS, CER...). What is
built on them, who agrees with whom and on which object, is in
:mod:`visiofirm.services.agreement`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import UTC, date, datetime
from statistics import fmean

import cv2
import numpy as np
from numpy.typing import NDArray
from pydantic import JsonValue
from rapidfuzz.distance import Levenshtein
from scipy.optimize import linear_sum_assignment

from visiofirm.annotypes.coordinates import derived_bbox, point_of, points_of
from visiofirm.core.fields import AttributeDef
from visiofirm.core.geometry import rotated_corners
from visiofirm.domain import Annotation, AnnotationKind, Polygon

MATCH_IOU = 0.5
# How far off a joint counts, as a part of the size of its pose.
OKS_SIGMA = 0.1
# Polygons and rotated boxes are compared as masks this many pixels across.
RASTER = 256

Joint = tuple[float, float, int]


# ------------------------------------------------------------ transcriptions
def _normalise_text(text: str) -> str:
    return " ".join(text.split())


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate between two transcriptions, 0 (alike) to 1 (nothing in common)."""
    left, right = _normalise_text(reference), _normalise_text(hypothesis)
    if not left and not right:
        return 0.0
    return min(1.0, Levenshtein.distance(left, right) / max(len(left), len(right), 1))


def wer(reference: str, hypothesis: str) -> float:
    """Word error rate between two transcriptions, 0 to 1."""
    left, right = _normalise_text(reference).split(), _normalise_text(hypothesis).split()
    if not left and not right:
        return 0.0
    return min(1.0, Levenshtein.distance(left, right) / max(len(left), len(right), 1))


def is_ocr(items: Sequence[Annotation]) -> bool:
    return any(item.text is not None or item.text_meta is not None for item in items)


# -------------------------------------------------------------------- shapes
def oks(truth: Annotation, pose: Annotation) -> float:
    """How near a pose is to the true one, 0 to 1. As COCO has it, only the joints labelled in the truth count."""
    labelled = [(one, other) for one, other in _joints(truth, pose) if one[2] > 0]
    if not labelled:
        return 0.0
    area = _area(truth)
    return fmean(joint_nearness(one[0] - other[0], one[1] - other[1], area) for one, other in labelled)


def common_oks(a: Annotation, b: Annotation) -> float:
    """How alike two people's poses are, 0 to 1, by the joints that both labelled; the same in either order.

    One that either left out says nothing of where it is. With less than half of the joints of the pose that has
    fewer in common, the two cannot be compared, and are not alike.
    """
    near = common_joints(a, b)
    fewer = min(sum(joint[2] > 0 for joint in points_of(pose)) for pose in (a, b))
    return fmean(near) if near and 2 * len(near) >= fewer else 0.0


def common_joints(a: Annotation, b: Annotation) -> list[float]:
    """How near the two are to each other, 0 to 1, in each joint that both show."""
    area = (_area(a) + _area(b)) / 2
    return [
        joint_nearness(one[0] - other[0], one[1] - other[1], area)
        for one, other in _joints(a, b)
        if one[2] > 0 and other[2] > 0
    ]


def _joints(a: Annotation, b: Annotation) -> list[tuple[Joint, Joint]]:
    """Joint by joint; none where the skeletons differ."""
    left, right = points_of(a), points_of(b)
    return list(zip(left, right, strict=True)) if len(left) == len(right) else []


def _area(pose: Annotation) -> float:
    box = pose.box or derived_bbox([joint for joint in points_of(pose) if joint[2] > 0])
    return box.width * box.height if box is not None else 0.0


def joint_nearness(across: float, down: float, area: float) -> float:
    """1 for a joint in its place, less the further off it is for a pose of this size."""
    return math.exp(-(across**2 + down**2) / (2 * max(area, 1.0) * OKS_SIGMA**2))


def iou(a: Annotation, b: Annotation) -> float:
    """Overlap of two objects' shapes; an image's class always overlaps itself.

    Objects of different tasks never match: a box and a polygon of the same car
    answer different questions.
    """
    if a.task_id != b.task_id:
        return 0.0
    kinds = {a.kind, b.kind}
    if AnnotationKind.CLASSIFICATION in kinds:
        return 1.0
    if AnnotationKind.KEYPOINTS in kinds:
        return common_oks(a, b) if len(kinds) == 1 else 0.0
    if AnnotationKind.POINT in kinds:
        return _closeness(a, b) if len(kinds) == 1 else 0.0
    if kinds in ({AnnotationKind.RECT}, {AnnotationKind.POLYLINE}):
        return a.box.iou(b.box) if a.box is not None and b.box is not None else 0.0
    if AnnotationKind.POLYLINE in kinds:
        return 0.0
    return _outline_iou(_outline(a), _outline(b))


def _closeness(a: Annotation, b: Annotation) -> float:
    """Two points: 1 in the same place, 0 from ten pixels apart."""
    (ax, ay), (bx, by) = point_of(a), point_of(b)
    return max(0.0, 1.0 - math.hypot(ax - bx, ay - by) / 10.0)


def _outline(item: Annotation) -> list[float]:
    if item.kind is AnnotationKind.OBBOX:
        return rotated_corners(item)
    if item.kind is AnnotationKind.RECT and item.box is not None:
        x, y, w, h = item.box.xywh
        return [x, y, x + w, y, x + w, y + h, x, y + h]
    return list(item.polygon.points) if item.polygon else []


def _outline_iou(left: list[float], right: list[float]) -> float:
    if not left or not right:
        return 0.0
    # Rasterised over their common bounds: exact enough to rank matches, and
    # the same code for any polygon, convex or not.
    bounds = Polygon.from_flat([*left, *right]).bbox
    scale = (RASTER - 1) / max(bounds.width, bounds.height, 1.0)
    masks = []
    for flat in (left, right):
        mask = np.zeros((RASTER, RASTER), np.uint8)
        points = (np.asarray(flat).reshape(-1, 2) - (bounds.x, bounds.y)) * scale
        cv2.fillPoly(mask, [np.round(points).astype(np.int32)], 1)
        masks.append(mask.astype(bool))
    union = np.logical_or(*masks).sum()
    return float(np.logical_and(*masks).sum() / union) if union else 0.0


# ------------------------------------------------------------ whole passes
def assign(left: Sequence[Annotation], right: Sequence[Annotation]) -> list[tuple[int, int, float]]:
    """One-to-one pairs ``(i, j, iou)`` that overlap enough, the total overlap as large as can be."""
    if not left or not right:
        return []
    return pair_off(np.array([[iou(a, b) for b in right] for a in left]), MATCH_IOU)


def pair_off(overlaps: NDArray[np.float64], enough: float) -> list[tuple[int, int, float]]:
    """One-to-one pairs ``(row, column, overlap)`` that overlap enough, their total as large as can be."""
    rows, columns = linear_sum_assignment(np.where(overlaps >= enough, overlaps, 0.0), maximize=True)
    paired = zip(rows.tolist(), columns.tolist(), overlaps[rows, columns].tolist(), strict=True)
    return [(row, column, overlap) for row, column, overlap in paired if overlap >= enough]


def f1(a: Sequence[Annotation], b: Sequence[Annotation]) -> float:
    """Pass agreement, 0 to 1.

    Boxes, polygons and classes agree on matched objects with the same label.
    OCR text regions match by IoU and then score their transcriptions by CER:
    the detection F1 times one minus the mean character error rate.
    """
    if not a and not b:
        return 1.0
    if is_ocr([*a, *b]):
        matched = assign(a, b)
        if not matched:
            return 0.0
        detection = 2 * len(matched) / (len(a) + len(b))
        text_score = fmean(max(0.0, 1.0 - cer(a[i].text or "", b[j].text or "")) for i, j, _ in matched)
        return detection * text_score
    agreed = sum(1 for i, j, _ in assign(a, b) if a[i].label == b[j].label)
    return 2 * agreed / (len(a) + len(b))


# ------------------------------------------------------------- item fields
def field_score(defn: AttributeDef, left: JsonValue | None, right: JsonValue | None) -> float:
    """How alike two values of one item field are, 0 to 1.

    * choice and boolean: exact;
    * multi: Jaccard;
    * number and count: within ``tolerance`` (default 0);
    * rating: within +-k (``tolerance``, default 1);
    * text: 1 - CER;
    * date and datetime: within ``tolerance`` days (default 0).
    """
    left_missing, right_missing = (value is None or value == "" or value == [] for value in (left, right))
    if left_missing or right_missing:
        return float(left_missing and right_missing)
    if defn.type == "text":
        return max(0.0, 1.0 - cer(str(left), str(right)))
    if defn.type == "multi":
        return _jaccard(left, right)
    apart = None
    if defn.type in ("number", "count", "rating"):
        apart = _difference(left, right)
    elif defn.type == "date":
        apart = _days_between(_parse_date(left), _parse_date(right))
    elif defn.type == "datetime":
        apart = _days_between(_parse_datetime(left), _parse_datetime(right))
    if apart is None:
        return float(left == right)
    default = 1.0 if defn.type == "rating" else 0.0
    return float(apart <= (default if defn.tolerance is None else defn.tolerance) + 1e-9)


def _jaccard(left: JsonValue, right: JsonValue) -> float:
    a = {str(item) for item in left} if isinstance(left, list) else set()
    b = {str(item) for item in right} if isinstance(right, list) else set()
    union = a | b
    return len(a & b) / len(union) if union else 1.0


def _difference(left: JsonValue, right: JsonValue) -> float | None:
    """How far apart two numbers are; ``None`` when either is not one."""
    if isinstance(left, bool) or isinstance(right, bool):
        return None
    if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
        return None
    return abs(float(left) - float(right))


def _days_between(left: date | None, right: date | None) -> float | None:
    if left is None or right is None:
        return None
    return abs((left - right).total_seconds()) / 86400.0


def _parse_date(value: JsonValue) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _parse_datetime(value: JsonValue) -> datetime | None:
    """A moment; one without a zone is read as UTC, so that both kinds compare."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
