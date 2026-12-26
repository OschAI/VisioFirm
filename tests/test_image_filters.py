"""The filter compiler and the sorts."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import analytics_fixtures
import numpy as np
import pytest
from analytics_fixtures import (
    _by_filter,
)

api = analytics_fixtures.api
rich = analytics_fixtures.rich

pytestmark = pytest.mark.slow


def _page(client, project: str, **params) -> list[str]:
    response = client.get(f"/projects/{project}/images/page", params={"limit": 100, **params})
    assert response.status_code == 200, response.text
    return [item["filename"] for item in response.json()["items"]]


# ---------------------------------------------------------------- filters
def test_filter_compiler_rules(api, rich):
    c = api["client"]
    p = rich["name"]
    assert _by_filter(c, p, {"key": "class", "op": "eq", "value": "car"}) == [
        "i0.png",
        "i2.png",
        "i3.png",
        "i6.png",
    ]
    assert _by_filter(c, p, {"key": "class", "op": "ne", "value": "car"}) == ["i1.png", "i4.png", "i5.png"]
    assert _by_filter(c, p, {"key": "attribute", "name": "occluded", "op": "eq", "value": True}) == ["i0.png"]
    assert _by_filter(c, p, {"key": "attribute", "name": "occluded", "op": "exists", "value": True}) == [
        "i0.png",
        "i2.png",
    ]
    assert _by_filter(c, p, {"key": "attribute", "name": "occluded", "op": "exists", "value": False}) == [
        "i1.png",
        "i3.png",
        "i4.png",
        "i5.png",
        "i6.png",
    ]
    assert _by_filter(c, p, {"key": "tag", "op": "has", "value": "night"}) == ["i0.png", "i2.png", "i3.png"]
    assert _by_filter(c, p, {"key": "tag", "op": "ne", "value": "night"}) == [
        "i1.png",
        "i4.png",
        "i5.png",
        "i6.png",
    ]
    assert _by_filter(c, p, {"key": "field", "name": "mood", "op": "eq", "value": "bad"}) == [
        "i1.png",
        "i3.png",
        "i6.png",
    ]
    assert _by_filter(c, p, {"key": "field", "name": "rating", "op": "gte", "value": 4}) == [
        "i0.png",
        "i2.png",
    ]
    assert _by_filter(c, p, {"key": "field", "name": "tags", "op": "has", "value": "urban"}) == [
        "i0.png",
        "i5.png",
    ]
    assert _by_filter(c, p, {"key": "meta", "name": "site", "op": "eq", "value": "north"}) == [
        "i0.png",
        "i2.png",
    ]
    assert _by_filter(c, p, {"key": "meta", "name": "site", "op": "exists", "value": False}) == [
        "i4.png",
        "i5.png",
        "i6.png",
    ]
    assert _by_filter(c, p, {"key": "annotator", "op": "eq", "value": api["owner"]}) == [
        "i0.png",
        "i2.png",
        "i6.png",
    ]
    assert _by_filter(c, p, {"key": "annotator", "op": "eq", "value": api["mate"]}) == [
        "i0.png",
        "i1.png",
        "i5.png",
    ]
    assert _by_filter(c, p, {"key": "reviewer", "op": "eq", "value": api["owner"]}) == ["i0.png", "i2.png"]
    assert _by_filter(c, p, {"key": "reviewer", "op": "eq", "value": api["mate"]}) == ["i1.png", "i5.png"]
    assert _by_filter(c, p, {"key": "status", "op": "eq", "value": "done"}) == [
        "i0.png",
        "i1.png",
        "i2.png",
        "i5.png",
        "i6.png",
    ]
    assert _by_filter(c, p, {"key": "status", "op": "eq", "value": "pre_annotated"}) == ["i3.png"]
    assert _by_filter(c, p, {"key": "status", "op": "eq", "value": "unannotated"}) == ["i4.png"]
    assert _by_filter(c, p, {"key": "confidence", "op": "gte", "value": 0.5}) == ["i3.png"]
    assert _by_filter(c, p, {"key": "confidence", "op": "lte", "value": 0.45}) == ["i3.png"]
    assert _by_filter(c, p, {"key": "confidence", "op": "between", "value": [0.3, 0.6]}) == ["i3.png"]
    assert _by_filter(c, p, {"key": "agreement", "op": "gte", "value": 0.9}) == ["i0.png"]
    assert _by_filter(c, p, {"key": "agreement", "op": "exists", "value": True}) == ["i0.png"]
    assert _by_filter(c, p, {"key": "comments", "op": "gte", "value": 1}) == ["i2.png"]
    assert _by_filter(c, p, {"key": "comments", "op": "exists", "value": True, "kind": "issue"}) == ["i2.png"]
    assert _by_filter(c, p, {"key": "size", "dimension": "width", "op": "gte", "value": 90}) == ["i2.png"]
    assert _by_filter(c, p, {"key": "size", "dimension": "min_side", "op": "lte", "value": 24}) == [
        "i1.png",
        "i4.png",
    ]
    assert _by_filter(c, p, {"key": "size", "dimension": "area", "op": "gte", "value": 5000}) == ["i2.png"]
    assert _by_filter(c, p, {"key": "origin", "op": "contains", "value": "demo"}) == ["i3.png", "i6.png"]
    assert _by_filter(c, p, {"key": "origin", "op": "eq", "value": "model:*"}) == ["i3.png", "i6.png"]
    today = datetime.now(UTC).date().isoformat()
    assert _by_filter(c, p, {"key": "updated", "op": "between", "value": [today, today]}) == [
        "i0.png",
        "i1.png",
        "i2.png",
        "i3.png",
        "i4.png",
        "i5.png",
        "i6.png",
    ]
    assert _by_filter(c, p, {"key": "updated", "op": "between", "value": ["2020-01-01", "2020-12-31"]}) == []
    assert _by_filter(c, p, {"key": "updated", "op": "gte", "value": today}) == [
        "i0.png",
        "i1.png",
        "i2.png",
        "i3.png",
        "i4.png",
        "i5.png",
        "i6.png",
    ]
    assert _by_filter(c, p, {"key": "split", "op": "eq", "value": "val"}) == ["i0.png"]
    assert _by_filter(c, p, {"key": "text", "op": "contains", "value": "hello"}) == ["i0.png"]
    assert _by_filter(c, p, {"key": "filename", "op": "contains", "value": "i2"}) == ["i2.png"]
    assert _by_filter(c, p, {"key": "filename", "op": "not_in", "value": ["i0.png", "i1.png"]}) == [
        "i2.png",
        "i3.png",
        "i4.png",
        "i5.png",
        "i6.png",
    ]
    assert _by_filter(c, p, {"key": "objects", "op": "gte", "value": 1}) == [
        "i0.png",
        "i1.png",
        "i2.png",
        "i5.png",
        "i6.png",
    ]
    assert _by_filter(c, p, {"key": "predictions", "op": "gte", "value": 1}) == ["i3.png"]
    assert _by_filter(c, p, {"key": "flagged", "value": True}) == []
    # Legacy query parameters still work and combine with a tree.
    assert _page(c, p, has_class="dog", status="done") == ["i1.png", "i5.png"]
    both = c.get(
        f"/projects/{p}/images/page",
        params={"has_class": "dog", "filter": json.dumps({"key": "status", "op": "eq", "value": "done"})},
    )
    assert sorted(i["filename"] for i in both.json()["items"]) == ["i1.png", "i5.png"]


def test_filter_groups_nesting_and_validation(api, rich):
    c = api["client"]
    p = rich["name"]
    tree = {
        "op": "and",
        "rules": [
            {"key": "class", "op": "eq", "value": "car"},
            {
                "op": "or",
                "rules": [
                    {"key": "confidence", "op": "gte", "value": 0.8},
                    {"key": "tag", "op": "has", "value": "urban"},
                ],
            },
        ],
    }
    assert _by_filter(c, p, tree) == ["i0.png", "i3.png"]
    not_tree = {
        "op": "and",
        "rules": [
            {"op": "not", "rules": [{"key": "status", "op": "eq", "value": "done"}]},
        ],
    }
    assert _by_filter(c, p, not_tree) == ["i3.png", "i4.png"]
    shorthand = {
        "or": [
            {"key": "split", "op": "eq", "value": "val"},
            {"key": "status", "op": "eq", "value": "unannotated"},
        ]
    }
    assert _by_filter(c, p, shorthand) == ["i0.png", "i4.png"]
    bad = c.get(f"/projects/{p}/images/page", params={"filter": "{not json"})
    assert bad.status_code == 400, bad.text
    unknown = c.get(f"/projects/{p}/images/page", params={"filter": json.dumps({"key": "nope", "value": 1})})
    assert unknown.status_code == 400, unknown.text
    # attribute filters (query params) still work
    assert _page(c, p, **{"attr.occluded": "true"}) == ["i0.png"]


def test_similarity_filter(api, rich, monkeypatch):
    from visiofirm.config import get_settings
    from visiofirm.db.repository import ProjectRepository
    from visiofirm.services import similarity

    c = api["client"]
    p = rich["name"]
    repo = ProjectRepository.open(Path(get_settings().projects_dir) / p)
    ids = [rich["ids"][f"i{i}.png"] for i in range(7)]
    paths = [str((repo.images_dir / f"i{i}.png").resolve()) for i in range(7)]
    meta = [(image_id, repo.project_id, path) for image_id, path in zip(ids, paths, strict=True)]
    matrix = np.array(
        [[1.0, 0.0], [0.8, 0.6], [0.0, 1.0], [0.2, 0.2], [0.1, 0.9], [0.3, 0.5], [0.4, 0.4]], dtype=np.float32
    )

    class FakeEmbedder:
        def text(self, query: str) -> np.ndarray:
            assert query == "forklift"
            return np.array([1.0, 0.0], dtype=np.float32)

    monkeypatch.setattr(similarity, "load_vectors", lambda project_ids: (meta, matrix))
    monkeypatch.setattr(similarity, "embedder", lambda: FakeEmbedder())
    assert _by_filter(c, p, {"key": "similarity", "text": "forklift", "min_score": 0.5}) == [
        "i0.png",
        "i1.png",
    ]
    assert _by_filter(c, p, {"key": "similarity", "image": "i1.png", "min_score": 0.75}) == ["i0.png"]
    best = [f"i{n}.png" for n in (0, 1, 6, 5, 3, 4, 2)]
    asked = {"filter": json.dumps({"key": "similarity", "text": "forklift"})}
    assert _page(c, p, **asked) == best
    assert _page(c, p, **asked, order="id") == sorted(best)
    assert [image["filename"] for image in c.get(f"/projects/{p}/images", params=asked).json()] == best
    first = c.get(f"/projects/{p}/images/page", params={**asked, "limit": 3}).json()
    after = {**asked, "limit": 9, "after": first["next_cursor"]}
    assert [image["filename"] for image in first["items"]] == best[:3]
    assert _page(c, p, **after) == best[3:]
    arguments = {"project": p, "filter": {"key": "similarity", "text": "forklift"}}
    told = c.post("/agent/tools/query_images", json={"arguments": arguments}, headers=api["owner_headers"])
    assert [item["image"] for item in told.json()["structuredContent"]["items"]] == best
    place = c.get(f"/projects/{p}/images/position", params={**asked, "filename": "i5.png"})
    assert place.json() == {"index": 3}
    refused = c.get(f"/projects/{p}/images/page", params={"order": "-similarity"})
    assert refused.status_code == 400
    missing = c.get(
        f"/projects/{p}/images/page",
        params={"filter": json.dumps({"key": "similarity", "text": "", "min_score": 0.5})},
    )
    assert missing.status_code == 400


# ------------------------------------------------------------------ sorts
def test_sort_options_and_cursor_paging(api, rich):
    c = api["client"]
    p = rich["name"]
    assert _page(c, p, order="-updated") == [
        "i6.png",
        "i5.png",
        "i4.png",
        "i3.png",
        "i2.png",
        "i1.png",
        "i0.png",
    ]
    assert _page(c, p, order="updated") == [
        "i0.png",
        "i1.png",
        "i2.png",
        "i3.png",
        "i4.png",
        "i5.png",
        "i6.png",
    ]
    # Only i3 has predictions; the rest are null-last.
    assert _page(c, p, order="-max_confidence")[0] == "i3.png"
    assert _page(c, p, order="-confidence")[0] == "i3.png"
    assert _page(c, p, order="min_confidence")[0] == "i3.png"
    assert _page(c, p, order="-uncertainty")[0] == "i3.png"
    assert _page(c, p, order="-agreement")[0] == "i0.png"
    assert _page(c, p, order="-objects")[:5] == ["i0.png", "i1.png", "i2.png", "i5.png", "i6.png"]
    assert _page(c, p, order="-comments")[0] == "i2.png"
    assert _page(c, p, order="-col:rating")[:4] == ["i2.png", "i0.png", "i5.png", "i1.png"]

    # Cursors walk every page for the new sorts and the custom column sort.
    for order, expected in (
        ("-updated", ["i6.png", "i5.png", "i4.png", "i3.png", "i2.png", "i1.png", "i0.png"]),
        ("-max_confidence", None),
        ("-objects", None),
        ("-comments", None),
        ("-uncertainty", None),
        ("-col:rating", None),
    ):
        seen: list[str] = []
        after = None
        pages = 0
        while True:
            params = {"limit": 2, "order": order}
            if after:
                params["after"] = after
            response = c.get(f"/projects/{p}/images/page", params=params)
            assert response.status_code == 200, response.text
            body = response.json()
            seen.extend(item["filename"] for item in body["items"])
            pages += 1
            after = body["next_cursor"]
            if not after or pages > 10:
                break
        assert len(seen) == 7 and len(set(seen)) == 7, (order, seen)
        if expected is not None:
            assert seen == expected
    pos = c.get(f"/projects/{p}/images/position", params={"filename": "i6.png", "order": "-updated"})
    assert pos.status_code == 200 and pos.json()["index"] == 0
    pos = c.get(f"/projects/{p}/images/position", params={"filename": "i0.png", "order": "-updated"})
    assert pos.json()["index"] == 6
    pos = c.get(f"/projects/{p}/images/position", params={"filename": "i2.png", "order": "-col:rating"})
    assert pos.json()["index"] == 0
    bad = c.get(f"/projects/{p}/images/page", params={"order": "-nope"})
    assert bad.status_code == 400
    invalid = c.get(f"/projects/{p}/images/page", params={"order": "-updated", "after": "!!not-a-cursor"})
    assert invalid.status_code == 400


def test_w14b_column_filters_fold_into_the_compiler(api, rich):
    c = api["client"]
    p = rich["name"]
    legacy = c.get(f"/projects/{p}/images/page", params={"limit": 50, "filter": "col.rating__gte=4"})
    assert legacy.status_code == 200, legacy.text
    assert sorted(i["filename"] for i in legacy.json()["items"]) == ["i0.png", "i2.png"]
    folded = _by_filter(c, p, {"key": "col", "column": "rating", "op": "gte", "value": 4})
    assert folded == ["i0.png", "i2.png"]
    col_key = _by_filter(c, p, {"key": "col.rating", "op": "gte", "value": 4})
    assert col_key == ["i0.png", "i2.png"]
    multi = _by_filter(c, p, {"key": "col", "column": "tags", "op": "has", "value": "urban"})
    assert multi == ["i0.png", "i5.png"]
    # Legacy column filter expression + structured tree combine.
    combined = c.get(
        f"/projects/{p}/images/page",
        params={
            "limit": 50,
            "filter": [
                "col.rating__gte=4",
                json.dumps({"key": "tag", "op": "has", "value": "night"}),
            ],
        },
    )
    assert combined.status_code == 200, combined.text
    assert sorted(i["filename"] for i in combined.json()["items"]) == ["i0.png", "i2.png"]


def test_split_images_keeps_assigned_splits() -> None:
    from visiofirm.services.exports.splits import split_images

    paths = [f"/img/{letter}.png" for letter in "abcdef"]
    assigned = {paths[0]: "val", paths[1]: "test"}
    splits = split_images(
        paths, ["train", "val", "test"], {"train": 50, "val": 25, "test": 25}, assigned=assigned
    )
    assert paths[0] in splits["val"] and paths[1] in splits["test"]
    assert sorted(splits["train"] + splits["val"] + splits["test"]) == sorted(paths)
    assert (len(splits["train"]), len(splits["val"]), len(splits["test"])) == (2, 2, 2)
    # Assigned splits outside the requested choices are kept instead of failing the export.
    kept = split_images(paths, ["train"], {"train": 100}, assigned={paths[0]: "val"})
    assert kept["val"] == [paths[0]] and len(kept["train"]) == 5
