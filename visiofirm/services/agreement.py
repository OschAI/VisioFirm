"""How far several annotations of one image agree, object by object.

Each person's objects are matched to everyone else's one to one, by overlap
(Hungarian assignment on IoU, whatever the label, at an IoU of 0.5 or more),
so a box two people drew around the same car is one object even when they
named it differently. That gives the Compare tab its rows:

* **agreed** -- every participant drew it, with the same label;
* **conflict** -- the participants who drew it disagree on its label;
* **missing** -- some participants did not draw it at all.

The image's agreement is the mean, over every pair of participants, of their
F1: twice the objects they matched with the same label, over the objects both
drew. Two empty annotations agree perfectly. An image's class (Classification)
matches whatever its geometry, so there the score compares labels alone.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import combinations
from statistics import fmean
from typing import Literal

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon
from visiofirm.utils.export_utils import rotated_corners

MATCH_IOU = 0.5
# Polygons and rotated boxes are compared as masks this many pixels across.
RASTER = 256

ObjectState = Literal["agreed", "conflict", "missing"]


@dataclass(frozen=True, slots=True)
class Participant:
    """One annotation of the image being compared: a person's set, the final one, or the model's."""

    key: str
    objects: Sequence[Annotation]


@dataclass(slots=True)
class Cluster:
    """One object as the participants drew it: at most one annotation from each."""

    members: dict[str, Annotation] = field(default_factory=dict)
    iou: float = 1.0

    def label(self) -> str:
        """The label most participants gave it; the first one given on a tie."""
        return Counter(a.label for a in self.members.values()).most_common(1)[0][0]

    def state(self, participants: int) -> ObjectState:
        if len({a.label for a in self.members.values()}) > 1:
            return "conflict"
        members = list(self.members.values())
        if _is_ocr(members):
            texts = [m.text or "" for m in members]
            if len(texts) > 1 and max(cer(a, b) for i, a in enumerate(texts) for b in texts[i + 1 :]) > 0.1:
                return "conflict"
        return "agreed" if len(self.members) == participants else "missing"

    def transcription_cer(self) -> float | None:
        """The largest pairwise character error rate between the members' transcriptions."""
        members = list(self.members.values())
        if not _is_ocr(members):
            return None
        texts = [m.text or "" for m in members]
        pairs = [cer(a, b) for i, a in enumerate(texts) for b in texts[i + 1 :]]
        return round(max(pairs), 4) if pairs else 0.0

    def merged(self) -> Annotation:
        """The object to keep: boxes averaged over who gave it the winning label, else the first such shape.

        For OCR, the winning label's first voter's transcription and metadata are kept.
        """
        label = self.label()
        voters = [a for a in self.members.values() if a.label == label]
        first = voters[0]
        text_fields = {
            "text": first.text,
            "reading_order": first.reading_order,
            "text_meta": first.text_meta,
        }
        if first.kind is not AnnotationKind.RECT or any(a.kind is not AnnotationKind.RECT for a in voters):
            return Annotation(
                label=label,
                kind=first.kind,
                box=first.box,
                polygon=first.polygon,
                rotation=first.rotation,
                geometry=first.geometry,
                attributes=first.attributes,
                task_id=first.task_id,
                **text_fields,
            )
        box = BBox(*(fmean(v) for v in zip(*(a.box.xywh for a in voters), strict=True)))
        return Annotation(
            label=label,
            kind=AnnotationKind.RECT,
            box=box,
            attributes=first.attributes,
            task_id=first.task_id,
            **text_fields,
        )


@dataclass(frozen=True, slots=True)
class Comparison:
    clusters: list[Cluster]
    pairwise: dict[tuple[str, str], float]

    @property
    def agreement(self) -> float | None:
        return fmean(self.pairwise.values()) if self.pairwise else None


def _normalise_text(text: str) -> str:
    return " ".join(text.split())


def _edit_distance(left: str, right: str) -> int:
    from rapidfuzz.distance import Levenshtein

    return int(Levenshtein.distance(left, right))


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate between two transcriptions, 0 (alike) to 1 (nothing in common)."""
    left, right = _normalise_text(reference), _normalise_text(hypothesis)
    if not left and not right:
        return 0.0
    return min(1.0, _edit_distance(left, right) / max(len(left), len(right), 1))


def wer(reference: str, hypothesis: str) -> float:
    """Word error rate between two transcriptions, 0 to 1."""
    left, right = _normalise_text(reference).split(), _normalise_text(hypothesis).split()
    if not left and not right:
        return 0.0
    return min(1.0, _word_distance(left, right) / max(len(left), len(right), 1))


def _word_distance(left: Sequence[str], right: Sequence[str]) -> int:
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, start=1):
        current = [i]
        for j, b in enumerate(right, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1]


def _is_ocr(items: Sequence[Annotation]) -> bool:
    return any(item.text is not None or item.text_meta is not None for item in items)


def _outline(item: Annotation) -> list[float]:
    if item.kind is AnnotationKind.OBBOX:
        return rotated_corners(item)
    if item.kind is AnnotationKind.RECT and item.box is not None:
        x, y, w, h = item.box.xywh
        return [x, y, x + w, y, x + w, y + h, x, y + h]
    return list(item.polygon.points) if item.polygon else []


def iou(a: Annotation, b: Annotation) -> float:
    """Overlap of two objects' shapes; an image's class always overlaps itself.

    Objects of different tasks never match: a box and a polygon of the same car
    answer different questions.
    """
    if a.task_id != b.task_id:
        return 0.0
    if a.kind is AnnotationKind.CLASSIFICATION or b.kind is AnnotationKind.CLASSIFICATION:
        return 1.0
    if a.kind is AnnotationKind.KEYPOINTS or b.kind is AnnotationKind.KEYPOINTS:
        if a.kind is not b.kind:
            return 0.0
        from visiofirm.annotypes.keypoints import oks

        return oks(a, b)
    if a.kind is AnnotationKind.POINT or b.kind is AnnotationKind.POINT:
        if a.kind is not b.kind:
            return 0.0
        from visiofirm.annotypes.point import point_of

        ax, ay = point_of(a)
        bx, by = point_of(b)
        return max(0.0, 1.0 - math.hypot(ax - bx, ay - by) / 10.0)
    if a.kind is AnnotationKind.RECT and b.kind is AnnotationKind.RECT:
        return a.box.iou(b.box)
    if a.kind is AnnotationKind.POLYLINE or b.kind is AnnotationKind.POLYLINE:
        if a.kind is not b.kind or a.box is None or b.box is None:
            return 0.0
        return a.box.iou(b.box)
    outlines = [_outline(a), _outline(b)]
    if not all(outlines):
        return 0.0
    # Rasterised over their common bounds: exact enough to rank matches, and
    # the same code for any polygon, convex or not.
    bounds = Polygon.from_flat([v for flat in outlines for v in flat]).bbox
    scale = (RASTER - 1) / max(bounds.width, bounds.height, 1.0)
    masks = []
    for flat in outlines:
        mask = np.zeros((RASTER, RASTER), np.uint8)
        points = (np.asarray(flat).reshape(-1, 2) - (bounds.x, bounds.y)) * scale
        cv2.fillPoly(mask, [np.round(points).astype(np.int32)], 1)
        masks.append(mask.astype(bool))
    union = np.logical_or(*masks).sum()
    return float(np.logical_and(*masks).sum() / union) if union else 0.0


def _assign(left: Sequence[Annotation], right: Sequence[Annotation]) -> list[tuple[int, int, float]]:
    """One-to-one pairs ``(i, j, iou)`` that overlap enough, the total overlap as large as can be."""
    if not left or not right:
        return []
    overlaps = np.array([[iou(a, b) for b in right] for a in left])
    rows, cols = linear_sum_assignment(overlaps, maximize=True)
    return [
        (i, j, float(overlaps[i, j])) for i, j in zip(rows, cols, strict=True) if overlaps[i, j] >= MATCH_IOU
    ]


def f1(a: Sequence[Annotation], b: Sequence[Annotation]) -> float:
    """Pass agreement, 0 to 1.

    Boxes, polygons and classes agree on matched objects with the same label.
    OCR text regions match by IoU and then score their transcriptions by CER:
    the detection F1 times one minus the mean character error rate.
    """
    if not a and not b:
        return 1.0
    if _is_ocr([*a, *b]):
        matched = _assign(a, b)
        if not matched:
            return 0.0
        detection = 2 * len(matched) / (len(a) + len(b))
        text_score = fmean(max(0.0, 1.0 - cer(a[i].text or "", b[j].text or "")) for i, j, _ in matched)
        return detection * text_score
    agreed = sum(1 for i, j, _ in _assign(a, b) if a[i].label == b[j].label)
    return 2 * agreed / (len(a) + len(b))


def compare(participants: Sequence[Participant]) -> Comparison:
    clusters: list[Cluster] = []
    for participant in participants:
        objects = list(participant.objects)
        # Each cluster is represented by its first member: the one the
        # others were matched against.
        anchors = [next(iter(c.members.values())) for c in clusters]
        matched = set()
        for i, j, overlap in _assign(anchors, objects):
            clusters[i].members[participant.key] = objects[j]
            clusters[i].iou = min(clusters[i].iou, overlap)
            matched.add(j)
        clusters.extend(
            Cluster(members={participant.key: item}) for j, item in enumerate(objects) if j not in matched
        )
    pairwise = {(a.key, b.key): f1(a.objects, b.objects) for a, b in combinations(participants, 2)}
    return Comparison(clusters=clusters, pairwise=pairwise)
