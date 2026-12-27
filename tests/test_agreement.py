"""Matching several annotations of one image object to object, and scoring how far they agree."""

from __future__ import annotations

import pytest
import schema_fixtures
from schema_fixtures import _image_project, _import, _png, _put_schema, _schema

from visiofirm.annotypes.agreement import field_score
from visiofirm.core.fields import (
    AttributeDef,
    parse_field_schema,
)
from visiofirm.domain import Annotation, AnnotationKind, BBox, Polygon
from visiofirm.services import agreement
from visiofirm.services.agreement import Participant, compare, f1, iou
from visiofirm.services.field_agreement import compare_fields

client = schema_fixtures.client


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


def test_the_agreement_is_the_mean_of_every_two() -> None:
    a, b, c = [box("car", 0, 0)], [box("car", 0, 0)], [box("car", 500, 0)]
    found = compare([Participant("a", a), Participant("b", b), Participant("c", c)])
    assert found.pairwise == {("a", "b"): 1.0, ("a", "c"): 0.0, ("b", "c"): 0.0}
    assert found.agreement == pytest.approx(1 / 3)


def test_an_image_class_compares_by_label_alone() -> None:
    def label(name: str) -> Annotation:
        return Annotation(label=name, kind=AnnotationKind.CLASSIFICATION)

    result = compare([Participant("a", [label("cat")]), Participant("b", [label("dog")])])
    assert [c.state(2) for c in result.clusters] == ["conflict"]
    assert result.agreement == 0.0


def test_the_module_keeps_the_names_it_had() -> None:
    names = "MATCH_IOU RASTER Cluster Comparison ObjectState Participant cer compare f1 iou wer".split()
    assert sorted(agreement.__all__) == sorted(names)
    assert all(hasattr(agreement, name) for name in names)


def test_two_near_misses_do_not_stand_in_the_way_of_a_match() -> None:
    """IoU 0.6 between two boxes, and 0.49 across from each of them to another: more in all, neither enough."""
    ann = [box("car", 0, 0, 100, 10), box("car", 59, 0, 100, 10)]
    ben = [box("car", 25, 0, 100, 10), box("car", -34, 0, 100, 10)]
    assert f1(ann, ben) == 0.5
    states = [
        cluster.state(2) for cluster in compare([Participant("a", ann), Participant("b", ben)]).clusters
    ]
    assert states == ["agreed", "missing", "missing"]


# ------------------------------------------------------------- field agreement
def test_field_agreement_per_type_and_weights():
    defs = parse_field_schema(
        [
            {"key": "choice", "type": "select", "options": ["a", "b"]},
            {"key": "multi", "type": "multi", "options": ["x", "y", "z"]},
            {"key": "num", "type": "number", "tolerance": 1},
            {"key": "rating", "type": "rating"},
            {"key": "text", "type": "text"},
            {"key": "date", "type": "date", "tolerance": 2},
        ]
    )
    by_key = {d.key: d for d in defs}
    assert field_score(by_key["choice"], "a", "a") == 1.0
    assert field_score(by_key["choice"], "a", "b") == 0.0
    assert field_score(by_key["multi"], ["x", "y"], ["y", "z"]) == pytest.approx(1 / 3)
    assert field_score(by_key["multi"], [], []) == 1.0
    assert field_score(by_key["num"], 10, 11) == 1.0
    assert field_score(by_key["num"], 10, 11.5) == 0.0
    assert field_score(by_key["rating"], 3, 4) == 1.0
    assert field_score(by_key["rating"], 3, 5) == 0.0
    assert field_score(by_key["text"], "hello", "hello") == 1.0
    assert field_score(by_key["text"], "hello", "hallo") == pytest.approx(0.8)
    assert field_score(by_key["date"], "2026-01-01", "2026-01-03") == 1.0
    assert field_score(by_key["date"], "2026-01-01", "2026-01-04") == 0.0

    values = {
        "final": {
            "choice": "a",
            "multi": ["x"],
            "num": 10,
            "rating": 3,
            "text": "hello",
            "date": "2026-01-01",
        },
        "set:1": {
            "choice": "a",
            "multi": ["x", "y"],
            "num": 11,
            "rating": 5,
            "text": "hallo",
            "date": "2026-01-02",
        },
    }
    table = compare_fields(defs, values, {"text": 2.0})
    scores = {row.field: row.agreement for row in table}
    assert scores["choice"] == 1.0 and scores["num"] == 1.0 and scores["rating"] == 0.0
    assert scores["multi"] == 0.5 and scores["text"] == pytest.approx(0.8)


def test_the_merged_answer_is_what_more_than_half_gave():
    fields = parse_field_schema(
        [
            {"key": "sky", "type": "select", "options": ["clear", "cloudy"]},
            {"key": "tags", "type": "multi", "options": ["indoor", "blurry", "night"]},
            {"key": "note", "type": "text"},
        ]
    )
    answers = {
        "set:1": {"sky": "clear", "tags": ["indoor", "night"], "note": "a"},
        "set:2": {"sky": "cloudy", "tags": ["blurry", "indoor"], "note": "b"},
        "set:3": {"sky": "clear"},
    }
    merged = {row.field: row.merged for row in compare_fields(fields, answers, {})}
    assert merged == {"sky": "clear", "tags": ["indoor"], "note": None}
    two = {key: answers[key] for key in ("set:1", "set:2")}
    assert {row.field: row.merged for row in compare_fields(fields, two, {})} == {
        "sky": None,
        "tags": ["indoor"],
        "note": None,
    }


def test_compare_returns_field_table_and_task_agreement(client):
    project = _image_project(client, "Cmp")
    _import(client, project, {"a.png": _png(8), "b.png": _png(9)})
    doc = _schema(client, project)
    doc["fields"] = [
        {"key": "status", "type": "choice", "options": ["ok", "bad"]},
        {"key": "note", "type": "text"},
    ]
    doc["field_weights"] = {"note": 2.0}
    assert _put_schema(client, project, doc).status_code == 200
    image = client.get(f"/projects/{project}/images", params={"limit": 10}).json()[0]
    filename = image["filename"]
    image_id = image["id"]
    client.put(
        f"/projects/{project}/images/{filename}/annotations",
        json={"annotations": [{"label": "car", "bbox": [1, 1, 10, 10]}]},
    )
    client.put(
        f"/projects/{project}/items/{image_id}/response", json={"values": {"status": "ok", "note": "hello"}}
    )
    set_id = client.post(f"/projects/{project}/images/{filename}/sets", json={"start": "blank"}).json()["id"]
    client.put(
        f"/projects/{project}/sets/{set_id}/annotations",
        json={"annotations": [{"label": "car", "bbox": [1, 1, 10, 10]}], "submit": True},
    )
    client.put(
        f"/projects/{project}/items/{image_id}/response",
        params={"set": set_id, "draft": True},
        json={"values": {"status": "bad", "note": "hallo"}},
    )
    compared = client.get(f"/projects/{project}/images/{filename}/compare").json()
    assert compared["agreement"] == 1.0
    fields = {row["field"]: row for row in compared["fields"]}
    assert fields["status"]["agreement"] == 0.0 and fields["status"]["weight"] == 1.0
    assert fields["note"]["weight"] == 2.0 and fields["note"]["agreement"] == pytest.approx(0.8)
    assert (
        fields["status"]["values"]["final"] == "ok" and fields["status"]["values"][f"set:{set_id}"] == "bad"
    )
    assert [t["task"] for t in compared["tasks"]] == ["box"]
    assert compared["tasks"][0]["agreement"] == 1.0 and compared["tasks"][0]["metric"] == "iou"


# ------------------------------------------------------- review regressions
def test_datetime_agreement_handles_naive_and_aware_values():
    moment = AttributeDef.model_validate({"key": "t", "type": "datetime"})
    assert field_score(moment, "2026-01-02T03:04:05", "2026-01-02T03:04:05Z") == 1.0
    assert field_score(moment, "2026-01-02T03:04:05+00:00", "2026-01-02T03:04:05Z") == 1.0
