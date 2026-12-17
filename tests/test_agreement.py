"""Matching several annotations of one image object to object, and scoring how far they agree."""

from __future__ import annotations

import pytest

from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon
from visiofirm.services.agreement import Participant, compare, f1, iou


def box(label: str, x: float, y: float, w: float = 100, h: float = 100) -> Annotation:
    return Annotation(label=label, kind=AnnotationKind.RECT, box=BBox(x, y, w, h))


def test_two_empty_annotations_agree() -> None:
    assert f1([], []) == 1.0
    assert f1([box("car", 0, 0)], []) == 0.0


def test_a_shifted_box_still_matches_and_a_wrong_label_does_not_count() -> None:
    a = [box("car", 0, 0), box("dog", 300, 300)]
    b = [box("car", 10, 10), box("cat", 305, 300)]
    assert f1(a, b) == pytest.approx(0.5)


def test_matching_is_one_to_one() -> None:
    # Two boxes on one: only one of them is the match.
    assert f1([box("car", 0, 0)], [box("car", 0, 0), box("car", 5, 5)]) == pytest.approx(2 / 3)


def test_objects_are_grouped_across_people() -> None:
    result = compare(
        [
            Participant("ada", [box("car", 0, 0), box("dog", 300, 300), box("bus", 600, 0)]),
            Participant("ben", [box("car", 8, 0), box("cat", 300, 305)]),
            Participant("cy", [box("car", 0, 8), box("dog", 302, 300), box("bus", 600, 4)]),
        ]
    )
    states = sorted((c.label(), c.state(3), len(c.members)) for c in result.clusters)
    assert states == [("bus", "missing", 2), ("car", "agreed", 3), ("dog", "conflict", 3)]
    assert result.agreement == pytest.approx((0.4 + 1.0 + 0.4) / 3)
    car = next(c for c in result.clusters if c.label() == "car")
    assert car.merged().box.x == pytest.approx(8 / 3)
    assert car.iou < 1.0


def test_polygons_and_rotated_boxes_overlap_by_area() -> None:
    square = Annotation(
        label="a", kind=AnnotationKind.POLYGON, polygon=Polygon.from_flat([0, 0, 100, 0, 100, 100, 0, 100])
    )
    half = Annotation(
        label="a", kind=AnnotationKind.POLYGON, polygon=Polygon.from_flat([0, 0, 50, 0, 50, 100, 0, 100])
    )
    assert iou(square, half) == pytest.approx(0.5, abs=0.03)
    turned = Annotation(label="a", kind=AnnotationKind.OBBOX, box=BBox(0, 0, 100, 100), rotation=90)
    assert iou(square, turned) == pytest.approx(1.0, abs=0.03)


def test_an_image_class_compares_by_label_alone() -> None:
    def label(name: str) -> Annotation:
        return Annotation(label=name, kind=AnnotationKind.CLASSIFICATION)

    result = compare([Participant("a", [label("cat")]), Participant("b", [label("dog")])])
    assert [c.state(2) for c in result.clusters] == ["conflict"]
    assert result.agreement == 0.0
