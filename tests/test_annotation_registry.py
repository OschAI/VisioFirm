"""The annotation-type registry: the six built-in types, and what a plugin may do."""

from __future__ import annotations

import pytest

from visiofirm.annotypes import all_types, get_type, register_type
from visiofirm.domain import AnnotationKind, BBox, SetupType
from visiofirm.errors import ValidationFailed


def test_every_preset_names_a_registered_type():
    keys = {t.key for t in all_types()}
    assert {"box", "obb", "polygon", "classification", "mask", "box3d"} <= keys
    for setup in SetupType:
        if setup.preset_type is not None:
            assert get_type(setup.preset_type).media >= {setup.media}


@pytest.mark.parametrize(
    ("key", "kind", "scope"),
    [
        ("box", AnnotationKind.RECT, "object"),
        ("obb", AnnotationKind.OBBOX, "object"),
        ("polygon", AnnotationKind.POLYGON, "object"),
        ("classification", AnnotationKind.CLASSIFICATION, "item"),
        ("mask", AnnotationKind.MASK, "object"),
        ("box3d", AnnotationKind.BOX3D, "object"),
    ],
)
def test_builtin_types_keep_their_storage(key, kind, scope):
    found = get_type(key)
    assert found.kind is kind and found.scope == scope
    assert found.geometry.model_json_schema()["type"] == "object"


def test_imports_land_in_the_shape_a_type_holds():
    box = BBox(1, 2, 10, 8)
    corners = [1.0, 2.0, 11.0, 2.0, 11.0, 10.0, 1.0, 10.0]
    assert get_type("box").from_import("car", box=box, polygon=None, rotation=0).kind is AnnotationKind.RECT
    rotated = get_type("obb").from_import("car", box=box, polygon=None, rotation=30)
    assert rotated.kind is AnnotationKind.OBBOX and rotated.rotation == 30
    outline = get_type("polygon").from_import("car", box=box, polygon=corners, rotation=0)
    assert outline.kind is AnnotationKind.POLYGON
    assert get_type("box3d").from_import("car", box=box, polygon=None, rotation=0) is None


def test_a_key_is_registered_once_and_unknown_keys_are_refused():
    with pytest.raises(ValidationFailed):
        register_type(get_type("box"))
    with pytest.raises(ValidationFailed):
        get_type("no-such-type")
