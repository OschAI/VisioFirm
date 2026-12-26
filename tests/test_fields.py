"""The shared field engine: attribute schemas, values, defaults and filters."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from visiofirm.core.fields import (
    AttributeDef,
    clean_value,
    dump_attribute_schema,
    dump_values,
    load_attribute_schema,
    load_values,
    missing_required,
    normalize_values,
    parse_attribute_schema,
    parse_field_schema,
    reconcile_values,
)
from visiofirm.core.skeletons import COCO17, dump_skeleton, load_skeleton, parse_skeleton
from visiofirm.db.field_conditions import attribute_conditions
from visiofirm.errors import ValidationFailed

SCHEMA = [
    {"key": "occluded", "type": "bool", "hotkey": "1"},
    {"key": "activity", "type": "select", "options": ["Standing", "Walking"], "required": True},
    {"key": "carrying", "type": "multi", "options": ["newspaper", "bag"]},
    {"key": "count", "type": "number", "default": 1},
    {"key": "note", "type": "text"},
]


def test_attribute_definitions_are_checked():
    with pytest.raises(ValidationError):
        AttributeDef(key="1bad", type="text")
    with pytest.raises(ValidationError):
        AttributeDef(key="act", type="select")  # select needs options
    with pytest.raises(ValidationError):
        AttributeDef(key="act", type="select", options=["a", "a"])
    with pytest.raises(ValidationError):
        AttributeDef(key="act", type="text", options=["a"])
    with pytest.raises(ValidationError):
        AttributeDef(key="n", type="number", default="one")
    with pytest.raises(ValidationError):
        AttributeDef(key="flag", type="bool", default=False, hotkey="0")


def test_schema_validation_refuses_duplicates_bad_hotkeys_and_track_on_images():
    with pytest.raises(ValidationFailed):
        parse_attribute_schema([{"key": "a", "type": "text"}, {"key": "a", "type": "bool"}])
    with pytest.raises(ValidationFailed):
        parse_attribute_schema(
            [
                {"key": "a", "type": "bool", "hotkey": "1"},
                {"key": "b", "type": "bool", "hotkey": "1"},
            ]
        )
    with pytest.raises(ValidationFailed):
        parse_attribute_schema([{"key": "a", "type": "text", "scope": "track"}], media="image")
    video = parse_attribute_schema([{"key": "a", "type": "text", "scope": "track"}], media="video")
    assert video[0].scope == "track"
    with pytest.raises(ValidationFailed):
        parse_attribute_schema({"not": "a list"})
    assert parse_attribute_schema(None) == []


def test_schema_round_trips_through_json():
    defs = parse_attribute_schema(SCHEMA)
    stored = dump_attribute_schema(defs)
    assert load_attribute_schema(stored) == defs
    assert load_attribute_schema("[]") == []
    assert dump_attribute_schema([]) == "[]"


def test_values_are_typed_checked_and_defaulted():
    defs = parse_attribute_schema(SCHEMA)
    values = normalize_values(
        defs,
        {"occluded": True, "activity": "Standing", "carrying": ["bag", "newspaper", "bag"], "note": "hi"},
    )
    assert values == {
        "occluded": True,
        "activity": "Standing",
        "carrying": ["bag", "newspaper"],
        "count": 1,
        "note": "hi",
    }
    # Empty values are not stored; defaults still apply.
    assert normalize_values(defs, {"activity": "", "carrying": [], "note": None}) == {"count": 1}
    for bad in (
        {"activity": "Running"},
        {"carrying": ["car"]},
        {"occluded": "yes"},
        {"count": "two"},
        {"count": True},
        {"note": 3},
        {"unknown": 1},
    ):
        with pytest.raises(ValidationFailed):
            normalize_values(defs, bad)
    # Unknown keys can be ignored, as when reading a dataset written before a field was removed.
    assert normalize_values(defs, {"old": 1, "note": "x"}, check_unknown=False) == {
        "count": 1,
        "note": "x",
    }
    assert normalize_values(defs, {"old": 1}, check_unknown=False) == {"count": 1}


def test_missing_required_treats_false_and_empty_as_unfilled():
    defs = parse_attribute_schema(SCHEMA)
    assert missing_required(defs, {"occluded": True}) == ["activity"]
    assert missing_required(defs, {"activity": "Standing"}) == []
    flag = parse_attribute_schema([{"key": "ok", "type": "bool", "required": True}])
    assert missing_required(flag, {"ok": False}) == ["ok"]
    assert missing_required(flag, {"ok": True}) == []


def test_stored_values_are_canonical_and_corrupt_reads_as_empty():
    text = dump_values({"b": ["x"], "a": True})
    assert text is not None and load_values(text) == {"a": True, "b": ["x"]}
    assert dump_values({}) is None
    assert load_values(None) == {} and load_values("{bad") == {} and load_values("[]") == {}


def test_filters_compile_for_sqlite_and_postgres():
    from sqlalchemy import Column, MetaData, String, Table, select

    defs = parse_attribute_schema(SCHEMA)
    by_key = {defn.key: [defn] for defn in defs}
    table = Table("annotation", MetaData(), Column("attributes", String))
    column = table.c.attributes
    filters = [("occluded", "true"), ("activity", "Standing"), ("carrying", "newspaper"), ("count", "2")]
    sqlite = attribute_conditions(column, filters, by_key, "sqlite")
    assert len(sqlite) == 4
    sqlite_sql = str(select(1).where(*sqlite).compile(compile_kwargs={"literal_binds": True}))
    assert "json_extract" in sqlite_sql and "json_each" in sqlite_sql and "json_type" in sqlite_sql
    assert "'Standing'" in sqlite_sql and "= 1" in sqlite_sql

    from sqlalchemy.dialects import postgresql

    pg = attribute_conditions(column, filters, by_key, "postgresql")
    pg_sql = str(select(1).where(*pg).compile(dialect=postgresql.dialect()))
    assert "jsonb_exists" in pg_sql and "->>" in pg_sql and "FLOAT" in pg_sql
    assert "jsonb_typeof" in pg_sql

    with pytest.raises(ValidationFailed):
        attribute_conditions(column, [("occluded", "maybe")], by_key, "sqlite")
    with pytest.raises(ValidationFailed):
        attribute_conditions(column, [("nope", "1")], by_key, "sqlite")
    with pytest.raises(ValidationFailed):
        attribute_conditions(column, [("count", "many")], by_key, "sqlite")


def test_coco17_skeleton_preset_and_validation():
    assert COCO17.name == "COCO person"
    assert len(COCO17.points) == 17 and COCO17.points[0].name == "nose"
    assert [5, 7] in [list(edge) for edge in COCO17.edges]
    assert parse_skeleton("coco17") == COCO17
    assert parse_skeleton(None) is None
    with pytest.raises(ValidationFailed):
        parse_skeleton("nope")
    with pytest.raises(ValidationFailed):
        parse_skeleton({"name": "bad", "points": [{"name": "a"}], "edges": [[0, 3]]})
    with pytest.raises(ValidationFailed):
        parse_skeleton({"name": "bad", "points": [{"name": "a"}, {"name": "a"}]})
    with pytest.raises(ValidationFailed):
        parse_skeleton({"name": "bad", "points": [{"name": "a"}, {"name": "b"}], "flip": [[0, 1], [1, 1]]})
    custom = parse_skeleton(
        {
            "name": "Hand",
            "points": ["thumb", {"name": "index", "color": "#ff0000"}],
            "edges": [[0, 1]],
            "flip": [[0, 1]],
        }
    )
    assert custom is not None and custom.points[1].color == "#ff0000"
    assert load_skeleton(dump_skeleton(custom)) == custom
    assert dump_skeleton(None) is None and load_skeleton(None) is None


def test_keypoint_helpers_mirror_and_oks():
    from visiofirm.annotypes.agreement import oks
    from visiofirm.annotypes.coordinates import points_of
    from visiofirm.annotypes.keypoints import KeypointsGeometry, mirror_points
    from visiofirm.domain import Annotation, AnnotationKind

    geometry = KeypointsGeometry(points=[(10, 10, 2), (20, 20, 2), (30, 30, 2)]).model_dump_json()
    pose = Annotation(label="person", kind=AnnotationKind.KEYPOINTS, geometry=geometry)
    assert points_of(pose) == [(10.0, 10.0, 2), (20.0, 20.0, 2), (30.0, 30.0, 2)]
    mirrored = mirror_points(points_of(pose), COCO17)
    # Left/right pair (1, 2) swaps, and x reflects about the pose's centre (20).
    assert mirrored[0] == (30.0, 10.0, 2)
    assert mirrored[1] == (10.0, 30.0, 2)
    assert mirrored[2] == (20.0, 20.0, 2)
    assert oks(pose, pose) == pytest.approx(1.0)
    shifted = keypoints_geometry_shifted(pose)
    assert 0.0 < oks(pose, shifted) < 1.0
    other = Annotation(
        label="person",
        kind=AnnotationKind.KEYPOINTS,
        geometry=KeypointsGeometry(points=[(1, 1, 2)]).model_dump_json(),
    )
    assert oks(pose, other) == 0.0


def keypoints_geometry_shifted(pose):
    from visiofirm.annotypes.keypoints import KeypointsGeometry
    from visiofirm.domain import Annotation, AnnotationKind

    geometry = KeypointsGeometry(
        points=[(x + 10, y + 10, v) for x, y, v in _pose_points(pose)]
    ).model_dump_json()
    return Annotation(label="person", kind=AnnotationKind.KEYPOINTS, geometry=geometry)


def _pose_points(pose):
    from visiofirm.annotypes.coordinates import points_of

    return points_of(pose)


def test_render_draws_keypoints_polylines_and_points(tmp_path):
    from PIL import Image

    from visiofirm.annotypes.keypoints import KeypointsGeometry
    from visiofirm.domain import Annotation, AnnotationKind, BBox
    from visiofirm.services.render import render

    path = tmp_path / "canvas.png"
    Image.new("RGB", (64, 48), (30, 30, 30)).save(path)
    annotations = [
        Annotation(
            label="person",
            kind=AnnotationKind.KEYPOINTS,
            box=BBox(10, 10, 12, 12),
            geometry=KeypointsGeometry(points=[(10, 10, 2), (22, 22, 1)]).model_dump_json(),
        ),
        Annotation(
            label="route",
            kind=AnnotationKind.POLYLINE,
            box=BBox(5, 5, 25, 25),
            geometry='{"points":[[5,5],[30,30]]}',
        ),
        Annotation(label="dot", kind=AnnotationKind.POINT, geometry='{"x":40,"y":20}'),
    ]
    data, transform = render(str(path), annotations)
    assert data[:2] == b"\xff\xd8"
    assert transform["width"] == 64 and transform["height"] == 48


def test_reconcile_values_keeps_only_what_the_schema_still_accepts():
    defs = parse_attribute_schema(SCHEMA)
    values = {
        "occluded": True,
        "activity": "Retired",  # option removed
        "carrying": ["bag", "tent"],  # one unknown choice
        "count": "many",  # wrong type
        "note": "kept",
        "gone": "dropped",  # key removed
    }
    assert reconcile_values(defs, values) == {"occluded": True, "note": "kept", "count": 1}
    assert reconcile_values(defs, None) == {"count": 1}


def test_mixed_type_filters_do_not_cast_other_classes_rows():
    from sqlalchemy import Column, MetaData, String, Table, select

    defs = [
        AttributeDef(key="size", type="number"),
        AttributeDef(key="size", type="text"),
    ]
    table = Table("annotation", MetaData(), Column("attributes", String))
    column = table.c.attributes
    conditions = attribute_conditions(column, [("size", "2")], {"size": defs}, "sqlite")
    sql = str(select(1).where(*conditions).compile(compile_kwargs={"literal_binds": True}))
    assert "json_type" in sql and "CAST" in sql
    # A bool filter on a class whose key is text is refused only when no type fits.
    with pytest.raises(ValidationFailed):
        attribute_conditions(
            column, [("flag", "maybe")], {"flag": [AttributeDef(key="flag", type="bool")]}, "sqlite"
        )
    mixed = attribute_conditions(
        column,
        [("flag", "maybe")],
        {"flag": [AttributeDef(key="flag", type="bool"), AttributeDef(key="flag", type="text")]},
        "sqlite",
    )
    assert mixed


def _that_rain_shows(**said) -> list:
    """A field shown when it rains, listed before the one that says so."""
    return parse_attribute_schema(
        [
            {"key": "drops", "type": "count", "show_if": {"field": "sky", "equals": "rain"}, **said},
            {"key": "sky", "type": "select", "options": ["sun", "rain"], "default": "rain"},
        ]
    )


def test_a_required_field_that_is_hidden_is_not_missing():
    defs = _that_rain_shows(required=True)
    assert missing_required(defs, {"sky": "sun"}) == []
    assert missing_required(defs, {"sky": "rain"}) == ["drops"]


def test_a_default_shows_the_fields_before_it():
    defs = _that_rain_shows(default=7)
    assert normalize_values(defs, {}) == {"sky": "rain", "drops": 7}
    assert normalize_values(defs, {"sky": "sun"}) == {"sky": "sun"}


@pytest.mark.parametrize("kind", ["date", "datetime"])
def test_an_emptied_date_is_no_value(kind):
    defs = parse_attribute_schema([{"key": "day", "type": kind}])
    assert normalize_values(defs, {"day": ""}) == {}


# ---------------------------------------------------------------- field engine
def test_new_field_types_and_options():
    choice = AttributeDef.model_validate({"key": "t", "type": "choice", "options": ["a", "b"]})
    assert choice.type == "choice"
    boolean = AttributeDef.model_validate({"key": "b", "type": "boolean"})
    assert boolean.type == "boolean"
    count = parse_field_schema(
        [{"key": "n", "type": "count", "min": 0, "max": 5, "derive": {"task": "ev", "mode": "must_match"}}]
    )[0]
    assert clean_value(count, 3) == 3
    with pytest.raises(ValueError):
        clean_value(count, -1)
    with pytest.raises(ValueError):
        clean_value(count, 1.5)
    rating = AttributeDef.model_validate({"key": "r", "type": "rating", "min": 1, "max": 5})
    assert clean_value(rating, 5) == 5
    with pytest.raises(ValueError):
        clean_value(rating, 6)
    date = AttributeDef.model_validate({"key": "d", "type": "date"})
    assert clean_value(date, "2026-01-02") == "2026-01-02"
    with pytest.raises(ValueError):
        clean_value(date, "2026-13-01")
    moment = AttributeDef.model_validate({"key": "t", "type": "datetime"})
    assert clean_value(moment, "2026-01-02T03:04:05Z").startswith("2026-01-02")
    with pytest.raises(ValueError):
        clean_value(moment, "not a time")
    assert clean_value(moment, "2026-01-02T03:04:05+15:59") == "2026-01-02T03:04:05+15:59"
    for far in ("+16:00", "-20:00"):  # PostgreSQL takes no such offset
        with pytest.raises(ValueError, match="under 16 hours"):
            clean_value(moment, f"2026-01-02T03:04:05{far}")
    text = AttributeDef.model_validate({"key": "code", "type": "text", "pattern": r"[A-Z]{2}\d{2}"})
    assert clean_value(text, "AB12") == "AB12"
    with pytest.raises(ValueError):
        clean_value(text, "ab12")
    with pytest.raises(ValidationError):
        AttributeDef.model_validate({"key": "x", "type": "number", "min": 5, "max": 1})
    with pytest.raises(ValidationError):
        AttributeDef.model_validate({"key": "x", "type": "text", "pattern": "("})
    with pytest.raises(ValidationError):
        AttributeDef.model_validate({"key": "x", "type": "number", "derive": {"task": "ev"}})
    with pytest.raises(ValidationFailed):
        parse_field_schema(
            [{"key": "a", "type": "text"}, {"key": "b", "type": "text", "show_if": {"field": "missing"}}]
        )
    with pytest.raises(ValidationFailed):
        parse_field_schema(
            [
                {"key": "a", "type": "text", "show_if": {"field": "b", "equals": "x"}},
                {"key": "b", "type": "text", "show_if": {"field": "c", "equals": "y"}},
                {"key": "c", "type": "text"},
            ]
        )
    nested = parse_field_schema(
        [
            {"key": "a", "type": "text"},
            {"key": "b", "type": "text", "show_if": {"field": "a", "in": ["x", "y"]}},
        ]
    )
    assert nested[1].show_if is not None and nested[1].show_if.matches("x")


def test_default_from_metadata_fills_missing_values():
    defs = parse_field_schema(
        [
            {"key": "device", "type": "text", "default_from": "meta.device"},
            {"key": "site", "type": "text", "default_from": "meta.missing"},
            {"key": "count", "type": "number", "default": 2},
        ]
    )
    values = normalize_values(defs, {}, meta={"device": "TC52"})
    assert values == {"device": "TC52", "count": 2}
    # An explicit answer wins over the metadata default.
    assert normalize_values(defs, {"device": "X"}, meta={"device": "TC52"})["device"] == "X"
    assert normalize_values(defs, {}, meta={"device": 12}) == {"count": 2}  # wrong type ignored
