"""How much two masks, or two boxes in space, overlap."""

from __future__ import annotations

import pytest

from visiofirm.domain import Annotation, AnnotationKind, Box3D, Mask
from visiofirm.services.evaluation.shapes import shared_shape


def _mask(height: int, *counts: int) -> Annotation:
    return Annotation(
        label="road", kind=AnnotationKind.MASK, mask=Mask(height, sum(counts) // height, counts)
    )


def _cuboid(x: float, width: float = 2, yaw: float = 0.0) -> Annotation:
    box = Box3D(cx=x, cy=0, cz=10, length=2, width=width, height=2, yaw=yaw)
    return Annotation(label="car", kind=AnnotationKind.BOX3D, box3d=box)


def test_masks_share_pixels() -> None:
    """Pixels 0 to 3 and 2 to 7 of 10: two in both, eight in one or the other."""
    assert shared_shape(_mask(2, 0, 4, 6), _mask(2, 2, 6, 2)) == 0.25
    assert shared_shape(_mask(2, 0, 4, 6), _mask(2, 0, 4, 6)) == 1.0
    assert shared_shape(_mask(2, 0, 4, 6), _mask(2, 4, 6)) == 0.0


def test_masks_of_two_sizes_do_not_overlap() -> None:
    """Both have the first four of their ten pixels."""
    assert shared_shape(_mask(2, 0, 4, 6), _mask(5, 0, 4, 6)) == 0.0


def test_empty_masks_do_not_overlap() -> None:
    assert shared_shape(_mask(2, 10), _mask(2, 10)) == 0.0


def test_boxes_in_space_share_volume() -> None:
    """Two of 8 cubic metres, one metre apart: 4 in both, 12 in all."""
    assert shared_shape(_cuboid(0), _cuboid(1)) == pytest.approx(1 / 3)
    assert shared_shape(_cuboid(0), _cuboid(0, width=4)) == pytest.approx(0.5)
    assert shared_shape(_cuboid(0), _cuboid(0)) == pytest.approx(1.0)
    assert shared_shape(_cuboid(0), _cuboid(2)) == 0.0


def test_a_turned_box_in_space_is_compared_by_its_bounds() -> None:
    """A square of 2 by 2 turned by 45 degrees is in one of 8 square metres."""
    assert shared_shape(_cuboid(0), _cuboid(0, yaw=0.7853981633974483)) == pytest.approx(0.5)


def test_different_shapes_do_not_overlap() -> None:
    assert shared_shape(_cuboid(0), _mask(2, 0, 10)) == 0.0
