"""Annotations read from a database row."""

from __future__ import annotations

import json
import math

import pytest

from visiofirm.domain import Annotation, Polygon
from visiofirm.errors import ValidationFailed

ROW = {
    "id": 7,
    "image_id": 3,
    "label": "car",
    "kind": "rect",
    "segmentation": None,
    "x": 1.0,
    "y": 2.0,
    "width": 30.0,
    "height": 40.0,
    "rotation": 0.0,
    "confidence": None,
}
CUBE = {"cx": 0.0, "cy": 0.0, "cz": 5.0, "length": 1.0, "width": 2.0, "height": 3.0}


def test_a_row_with_two_bad_boxes_reports_the_3d_one() -> None:
    flat = json.dumps({**CUBE, "length": 0.0})
    with pytest.raises(ValidationFailed, match="3D box needs a positive extent"):
        Annotation.from_row({**ROW, "width": -1.0, "box3d": flat})


def test_a_polygons_area_has_the_same_digits_on_every_python() -> None:
    # 73.5 where the sum is plain, as before Python 3.12.
    corners = [(3.25, 5.126), (13.75, 5.126), (13.75, 12.126000000000001), (3.25, 12.126000000000001)]
    assert repr(Polygon.from_pairs(corners).area) == "73.50000000000001"


@pytest.mark.parametrize("far", [1e200, 1e154])
def test_a_polygon_too_large_to_measure_has_an_area(far: float) -> None:
    assert Polygon.from_pairs([(far, far), (-far, far), (-far, -far), (far, -far)]).area == math.inf
