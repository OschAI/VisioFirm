"""Filters on dates, date times and multiple choices."""

from __future__ import annotations

import json

import pytest
import schema_fixtures
from schema_fixtures import _image_project, _import, _png, _put_schema, _schema, _wait_jobs

client = schema_fixtures.client


# ------------------------------------------------------- review regressions
def test_date_column_filters_compare_iso_dates(client):
    project = _image_project(client, "Dates")
    _import(client, project, {"a.png": _png(36), "b.png": _png(37), "c.png": _png(38)})
    doc = _schema(client, project)
    doc["fields"] = [{"key": "captured", "type": "date"}]
    doc["columns"] = [
        {
            "key": "captured",
            "name": "Captured",
            "source": {"type": "field", "field": "captured"},
            "format": "date",
        }
    ]
    assert _put_schema(client, project, doc).status_code == 200
    _wait_jobs(client)
    images = client.get(f"/projects/{project}/images").json()
    by_name = {image["filename"]: image["id"] for image in images}
    for filename, value in (("a.png", "2026-01-05"), ("b.png", "2026-02-10")):
        saved = client.put(
            f"/projects/{project}/items/{by_name[filename]}/response",
            json={"values": {"captured": value}},
        )
        assert saved.status_code == 200, saved.text

    january = client.get(
        f"/projects/{project}/images/page",
        params=[
            ("filter", "col.captured__gte=2026-01-01"),
            ("filter", "col.captured__lte=2026-01-31"),
            ("columns", "captured"),
        ],
    )
    assert january.status_code == 200, january.text
    assert [item["filename"] for item in january.json()["items"]] == ["a.png"]
    assert january.json()["items"][0]["columns"]["captured"]["text"] == "2026-01-05"
    counts = client.get(
        f"/projects/{project}/images/counts",
        params=[("filter", "col.captured__gte=2026-01-01"), ("filter", "col.captured__lte=2026-01-31")],
    )
    assert counts.status_code == 200 and counts.json()["matching"] == 1
    ordered = client.get(
        f"/projects/{project}/images/page", params={"sort": "-col:captured", "columns": "captured"}
    )
    assert ordered.status_code == 200
    assert [item["filename"] for item in ordered.json()["items"]][:2] == ["b.png", "a.png"]


def test_date_times_compare_as_moments_whatever_their_zone(client):
    """Four ways to write nearly the same evening, as a column and as an item field."""
    project = _image_project(client, "Moments")
    written = {
        "a.png": "2026-03-01T23:30:00-05:00",  # 04:30 on the 2nd, UTC
        "b.png": "2026-03-02T01:00:00+09:00",  # 16:00 on the 1st, UTC
        "c.png": "2026-03-01T20:00:00",  # no zone: UTC
        "d.png": "2026-03-01T21:15Z",
        "e.png": None,
    }
    _import(client, project, {name: _png(50 + index) for index, name in enumerate(written)})
    doc = _schema(client, project)
    doc["fields"] = [{"key": "shot_at", "type": "datetime"}]
    doc["columns"] = [
        {
            "key": "shot_at",
            "name": "Shot at",
            "source": {"type": "field", "field": "shot_at"},
            "format": "datetime",
        }
    ]
    assert _put_schema(client, project, doc).status_code == 200
    _wait_jobs(client)
    by_name = {image["filename"]: image["id"] for image in client.get(f"/projects/{project}/images").json()}
    for filename, value in written.items():
        if value is not None:
            saved = client.put(
                f"/projects/{project}/items/{by_name[filename]}/response", json={"values": {"shot_at": value}}
            )
            assert saved.status_code == 200, saved.text

    def found(op: str, value: object) -> str:
        """The images both spellings of the rule find, as letters."""
        answers = []
        for key in ("col", "field"):
            rule = json.dumps({"key": key, "name": "shot_at", "op": op, "value": value})
            page = client.get(f"/projects/{project}/images/page", params={"filter": rule})
            assert page.status_code == 200, page.text
            answers.append("".join(sorted(item["filename"][0] for item in page.json()["items"])))
        assert answers[0] == answers[1], (op, value, answers)
        return answers[0]

    assert found("gte", "2026-03-02") == "a"
    assert found("lte", "2026-03-01") == "bcd"
    assert found("gt", "2026-03-01") == "a"
    assert found("lt", "2026-03-01") == ""
    assert found("eq", "2026-03-01") == "bcd"
    assert found("ne", "2026-03-01") == "ae"
    assert found("gte", "2026-03-01T22:00:00+01:00") == "ad"
    assert found("eq", "2026-03-01T16:00:00Z") == "b"
    assert found("in", ["2026-03-02", "2026-03-01T20:00:00Z"]) == "ac"

    beyond = json.dumps({"key": "updated", "op": "lte", "value": "9999-12-31T23:59:59-12:00"})
    assert client.get(f"/projects/{project}/images/page", params={"filter": beyond}).status_code == 400

    ordered = client.get(f"/projects/{project}/images/page", params={"sort": "col:shot_at"}).json()["items"]
    assert "".join(item["filename"][0] for item in ordered).replace("e", "") == "bcda"


@pytest.mark.parametrize(
    ("op", "value", "expected"),
    [
        ("lte", "9999-12-31", 1),
        ("gt", "9999-12-31", 0),
        ("between", ["0001-01-01", "9999-12-31"], 1),
        ("gte", "0001-01-01", 1),
        ("lt", "0001-01-01T00:00:00-05:00", 0),
    ],
)
def test_updated_filters_reach_both_ends_of_the_calendar(client, op, value, expected):
    project = _image_project(client, "Edges")
    _import(client, project, {"a.png": _png(70)})
    box = {"label": client.get(f"/projects/{project}").json()["classes"][0], "bbox": [1, 1, 5, 5]}
    saved = client.put(f"/projects/{project}/images/a.png/annotations", json={"annotations": [box]})
    assert saved.status_code == 200, saved.text
    rule = json.dumps({"key": "updated", "op": op, "value": value})
    page = client.get(f"/projects/{project}/images/page", params={"filter": rule})
    assert page.status_code == 200, page.text
    assert len(page.json()["items"]) == expected

    before_year_one = json.dumps({"key": "updated", "op": "gte", "value": "0001-01-01T00:00:00+05:00"})
    assert (
        client.get(f"/projects/{project}/images/page", params={"filter": before_year_one}).status_code == 400
    )


def test_every_stored_date_time_can_be_filtered(client):
    """A far offset is a valid one, and what a retyped field still holds is no date but no error either."""
    project = _image_project(client, "Offsets")
    written = {
        "a.png": "2026-03-02T15:45:00+20:00",  # 19:45 on the 1st, UTC
        "b.png": "2026-02-28T00:30:00.250-23:59",  # 00:29 on the 1st, UTC
        "c.png": "2026-02-30",
        "d.png": "2026-03-01T25:00:00Z",
        "e.png": "0000-03-01",
        "f.png": "2026-03-01",
        "g.png": "2026-03-01T10:00:00+24:00",
    }
    _import(client, project, {name: _png(60 + index) for index, name in enumerate(written)})
    doc = _schema(client, project)
    doc["fields"] = [{"key": "seen", "type": "text"}]
    assert _put_schema(client, project, doc).status_code == 200
    by_name = {image["filename"]: image["id"] for image in client.get(f"/projects/{project}/images").json()}
    for filename, value in written.items():
        saved = client.put(
            f"/projects/{project}/items/{by_name[filename]}/response", json={"values": {"seen": value}}
        )
        assert saved.status_code == 200, saved.text
    doc = _schema(client, project)
    doc["fields"] = [{"key": "seen", "type": "datetime"}]
    retyped = client.put(f"/projects/{project}/schema", json={"document": doc, "confirm": True})
    assert retyped.status_code == 200, retyped.text

    def found(op: str, value: str) -> str:
        rule = json.dumps({"key": "field", "name": "seen", "op": op, "value": value})
        page = client.get(f"/projects/{project}/images/page", params={"filter": rule})
        assert page.status_code == 200, page.text
        return "".join(sorted(item["filename"][0] for item in page.json()["items"]))

    assert found("eq", "2026-03-01") == "abf"
    assert found("eq", "2026-03-01T19:45:00Z") == "a"
    assert found("eq", "2026-03-01T00:29:00.250Z") == "b"
    assert found("lt", "2026-03-01T00:29:00Z") == "f"


def test_multi_field_has_filter_matches_a_whole_choice(client):
    project = _image_project(client, "Has")
    _import(client, project, {"a.png": _png(39), "b.png": _png(40)})
    doc = _schema(client, project)
    doc["fields"] = [{"key": "labels", "type": "multi", "options": ["cat", "category", "dog"]}]
    doc["columns"] = [
        {
            "key": "labels",
            "name": "Labels",
            "source": {"type": "field", "field": "labels"},
            "format": "choice",
        }
    ]
    assert _put_schema(client, project, doc).status_code == 200
    _wait_jobs(client)
    images = {image["filename"]: image["id"] for image in client.get(f"/projects/{project}/images").json()}
    for filename, labels in (("a.png", ["cat", "dog"]), ("b.png", ["category"])):
        saved = client.put(
            f"/projects/{project}/items/{images[filename]}/response", json={"values": {"labels": labels}}
        )
        assert saved.status_code == 200, saved.text
    exact = client.get(
        f"/projects/{project}/images/page",
        params={"filter": "col.labels__has=cat", "columns": "labels"},
    )
    assert exact.status_code == 200, exact.text
    assert [item["filename"] for item in exact.json()["items"]] == ["a.png"]
    both_contains = client.get(
        f"/projects/{project}/images/page", params={"filter": "col.labels__contains=cat"}
    )
    assert [item["filename"] for item in both_contains.json()["items"]] == ["a.png", "b.png"]
