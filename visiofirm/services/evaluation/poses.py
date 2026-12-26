"""Poses, which may have joints that nobody labelled, compared as COCO compares them."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from statistics import fmean

import numpy as np

from visiofirm.annotypes.agreement import joint_nearness
from visiofirm.annotypes.coordinates import points_of
from visiofirm.db.evaluations import Compared
from visiofirm.domain import Annotation, BBox
from visiofirm.schemas.runs import EvaluationRequest
from visiofirm.services.evaluation.matching import Overlaps, confident, overlaps_of
from visiofirm.services.evaluation.shapes import shared_shape


def overlaps_of_poses(
    items: Iterable[Compared[Annotation]], asked: EvaluationRequest
) -> list[Overlaps[Annotation]]:
    """Of the predictions that are confident enough.

    A final pose without a labelled joint is not to be found, and a prediction there is neither right nor wrong.
    """
    return [_overlaps(item) for item in confident(items, asked.confidence_threshold)]


def _overlaps(item: Compared[Annotation]) -> Overlaps[Annotation]:
    unlabelled = [pose for pose in item.final if not _has_labelled_joint(pose)]
    labelled = [pose for pose in item.final if _has_labelled_joint(pose)]
    excused = [
        max((_nearness(pose, said) for pose in unlabelled if pose.label == said.label), default=0.0)
        for said in item.predicted
    ]
    return replace(overlaps_of(replace(item, final=labelled), shared_shape), excused=np.array(excused))


def _has_labelled_joint(pose: Annotation) -> bool:
    return any(visibility > 0 for _x, _y, visibility in points_of(pose))


def _nearness(unlabelled: Annotation, said: Annotation) -> float:
    """1 where every joint is in the pose's box grown by its own size on each side, less the further they are."""
    box, joints = unlabelled.box, points_of(said)
    if box is None or not joints:
        return 0.0
    return fmean(
        joint_nearness(*_distance(box, x, y), box.width * box.height) for x, y, _visibility in joints
    )


def _distance(box: BBox, x: float, y: float) -> tuple[float, float]:
    """From the grown box, across and down; 0 within it."""
    left, top = box.x - box.width, box.y - box.height
    return max(left - x, 0.0, x - left - 3 * box.width), max(top - y, 0.0, y - top - 3 * box.height)
