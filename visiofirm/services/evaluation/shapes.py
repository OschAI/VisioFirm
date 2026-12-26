"""How much two entries overlap, 0 to 1, by what they are."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from visiofirm.annotypes.agreement import iou, oks
from visiofirm.db.evaluations import Timed
from visiofirm.domain import Annotation, AnnotationKind, Box3D, Mask


def shared_shape(final: Annotation, predicted: Annotation) -> float:
    kinds = {final.kind, predicted.kind}
    if AnnotationKind.BOX3D in kinds:
        return _shared_box3d(final, predicted) if len(kinds) == 1 else 0.0
    if AnnotationKind.MASK in kinds:
        return _shared_mask(final.mask, predicted.mask) if final.mask and predicted.mask else 0.0
    if kinds == {AnnotationKind.KEYPOINTS}:
        return oks(final, predicted)
    return iou(final, predicted)


def same_frame(final: Timed, predicted: Timed) -> float:
    return float(final.frame == predicted.frame)


def shared_time(final: Timed, predicted: Timed) -> float:
    ends = [one.frame if one.end_frame is None else one.end_frame for one in (final, predicted)]
    starts = [final.frame, predicted.frame]
    return max(0, min(ends) - max(starts)) / max(1, max(ends) - min(starts))


def _shared_box3d(final: Annotation, predicted: Annotation) -> float:
    """By their boxes on the picture, where both have one; else by the bounds of each in space."""
    if final.box is not None and predicted.box is not None:
        return final.box.iou(predicted.box)
    if final.box3d is None or predicted.box3d is None:
        return 0.0
    (low, high), (other_low, other_high) = _bounds(final.box3d), _bounds(predicted.box3d)
    shared = _volume(np.maximum(low, other_low), np.minimum(high, other_high))
    union = _volume(low, high) + _volume(other_low, other_high) - shared
    return shared / union if union > 0 else 0.0


def _bounds(box: Box3D) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    corners = np.asarray(box.corners(), dtype=np.float64)
    return corners.min(axis=0), corners.max(axis=0)


def _volume(low: NDArray[np.float64], high: NDArray[np.float64]) -> float:
    return float(np.prod(np.maximum(high - low, 0.0)))


def _shared_mask(final: Mask, predicted: Mask) -> float:
    if (final.height, final.width) != (predicted.height, predicted.width):
        return 0.0
    left, right = _pixels(final), _pixels(predicted)
    union = int(np.logical_or(left, right).sum())
    return int(np.logical_and(left, right).sum()) / union if union else 0.0


def _pixels(mask: Mask) -> NDArray[np.bool_]:
    """The pixels of a mask, column by column: its counts are of those outside and inside in turn."""
    inside = np.arange(len(mask.counts)) % 2 == 1
    return np.repeat(inside, np.asarray(mask.counts, dtype=np.int64))
