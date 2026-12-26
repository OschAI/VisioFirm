"""What a client may send as the geometry of a text region."""

from __future__ import annotations

import pytest

from visiofirm.annotypes import get_type
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.annotations import AnnotationIn


@pytest.mark.parametrize(
    "geometry",
    [
        {"bbox": [None, 2, 10, 10]},
        {"bbox": [1, "two", 10, 10]},
        {"points": [1, 2, 3, 4, 5, {}]},
        {"bbox": [1, 2, 3, 4], "rotation": []},
    ],
)
def test_a_geometry_without_numbers_is_refused(geometry) -> None:
    with pytest.raises(ValidationFailed, match="needs numbers"):
        get_type("text_region").from_payload(AnnotationIn(label="text", geometry=geometry), "image")
