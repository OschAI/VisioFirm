"""W8: the filter compiler, sorts, bulk actions, time tracking, analytics, SDK and agent tools."""

from __future__ import annotations

import io
import json
import time
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

pytestmark = pytest.mark.slow


def _png(seed: int, width: int = 64, height: int = 48) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (height, width, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def api():
    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    suffix = uuid.uuid4().hex[:6]
    owner = f"anowner{suffix}"
    mate = f"anmate{suffix}"
    for name in (owner, mate):
        create_user(name.title(), "Analytics", name, f"{name}@analytics.test", "pw-long-enough", "acme")
    owner_key = generate_api_key(get_user_by_username(owner).id)
    mate_key = generate_api_key(get_user_by_username(mate).id)
    with TestClient(visiofirm.create_app()) as client:
        client.base_url = str(client.base_url) + "/api/v1"
        owner_headers = {"Authorization": f"Bearer {owner_key}"}
        mate_headers = {"Authorization": f"Bearer {mate_key}"}
        client.headers.update(owner_headers)
        org = client.post("/orgs", json={"name": f"Analytics Lab {suffix}"}).json()["slug"]
        member = client.put(
            f"/orgs/{org}/members", json={"username": mate, "role": "editor"}, headers=owner_headers
        )
        assert member.status_code == 200, member.text
        yield {
            "client": client,
            "org": org,
            "owner": owner,
            "mate": mate,
            "owner_headers": owner_headers,
            "mate_headers": mate_headers,
        }


def _ids(client, project: str) -> dict[str, int]:
    items = client.get(f"/projects/{project}/images/page", params={"limit": 500}).json()["items"]
    return {item["filename"]: item["id"] for item in items}


def _wait_job(client, job_id: str, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/jobs/{job_id}").json()
        if job["state"] in ("completed", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish")


def _bulk(client, project: str, body: dict, headers: dict | None = None) -> dict:
    response = client.post(f"/projects/{project}/images/bulk", json=body, headers=headers)
    assert response.status_code == 202, response.text
    return _wait_job(client, response.json()["id"])


@pytest.fixture(scope="module")
def rich(api):
    """One project with every filterable feature, read-only for the filter/sort/analytics tests."""
    c = api["client"]
    owner_h, mate_h = api["owner_headers"], api["mate_headers"]
    name = "AnRich"
    created = c.post(
        "/projects",
        json={"name": name, "setup_type": "Bounding Box", "classes": ["car", "dog"], "org": api["org"]},
    )
    assert created.status_code == 201, created.text
    sizes = [(64, 48), (32, 24), (100, 80), (64, 48), (20, 20), (64, 48), (64, 48)]
    upload = c.post(
        f"/projects/{name}/images",
        files=[
            ("files", (f"i{index}.png", _png(index, w, h), "image/png")) for index, (w, h) in enumerate(sizes)
        ],
        headers=owner_h,
    )
    assert upload.json()["added"] == 7, upload.text
    ids = _ids(c, name)

    car_schema = c.put(
        f"/projects/{name}/classes/car/schema",
        json={"attributes": [{"key": "occluded", "type": "bool"}, {"key": "note", "type": "text"}]},
        headers=owner_h,
    )
    assert car_schema.status_code == 200, car_schema.text
    dog_schema = c.put(
        f"/projects/{name}/classes/dog/schema",
        json={"attributes": [{"key": "size", "type": "select", "options": ["small", "large"]}]},
        headers=owner_h,
    )
    assert dog_schema.status_code == 200, dog_schema.text
    doc = c.get(f"/projects/{name}/schema", headers=owner_h).json()
    doc["fields"] = [
        {"key": "tags", "type": "multi", "options": ["day", "night", "urban"], "group": "Tags"},
        {"key": "rating", "type": "rating", "min": 1, "max": 5},
        {"key": "mood", "type": "choice", "options": ["good", "bad"]},
        {"key": "capture_date", "type": "date"},
    ]
    doc["columns"] = [
        {
            "key": "rating",
            "name": "Rating",
            "source": {"type": "field", "field": "rating"},
            "format": "number",
            "sortable": True,
            "filterable": True,
            "show_in_grid": True,
        },
        {
            "key": "tags",
            "name": "Tags",
            "source": {"type": "field", "field": "tags"},
            "format": "text",
            "sortable": True,
            "filterable": True,
            "show_in_grid": True,
        },
    ]
    updated = c.put(f"/projects/{name}/schema", json={"document": doc, "confirm": True}, headers=owner_h)
    assert updated.status_code == 200, updated.text

    box = {"bbox": [1, 1, 10, 10]}
    assert (
        c.put(
            f"/projects/{name}/images/i0.png/annotations",
            json={
                "annotations": [{"label": "car", **box, "attributes": {"occluded": True, "note": "alpha"}}]
            },
            headers=owner_h,
        ).status_code
        == 200
    )
    assert (
        c.put(
            f"/projects/{name}/images/i1.png/annotations",
            json={"annotations": [{"label": "dog", **box, "attributes": {"size": "small"}}]},
            headers=mate_h,
        ).status_code
        == 200
    )
    assert (
        c.put(
            f"/projects/{name}/images/i2.png/annotations",
            json={"annotations": [{"label": "car", **box, "attributes": {"occluded": False}}]},
            headers=owner_h,
        ).status_code
        == 200
    )
    preds_i3 = c.put(
        f"/projects/{name}/images/i3.png/predictions",
        json={
            "predictions": [
                {"label": "car", **box, "confidence": 0.9},
                {"label": "dog", **box, "confidence": 0.4},
            ],
            "origin": "model:demo",
        },
        headers=owner_h,
    )
    assert preds_i3.status_code == 200, preds_i3.text
    assert (
        c.put(
            f"/projects/{name}/images/i5.png/annotations",
            json={"annotations": [{"label": "dog", **box, "attributes": {"size": "large"}}]},
            headers=mate_h,
        ).status_code
        == 200
    )
    preds_i6 = c.put(
        f"/projects/{name}/images/i6.png/predictions",
        json={
            "predictions": [
                {"label": "car", **box, "confidence": 0.8},
                {"label": "dog", **box, "confidence": 0.2},
            ],
            "origin": "model:demo",
        },
        headers=owner_h,
    )
    assert preds_i6.status_code == 200, preds_i6.text
    accepted = c.post(
        f"/projects/{name}/predictions/accept",
        json={"min_confidence": 0.75, "images": ["i6.png"]},
        headers=owner_h,
    )
    assert accepted.json()["accepted"] == 1, accepted.text
    discarded = c.delete(f"/projects/{name}/predictions", params={"image": "i6.png"}, headers=owner_h)
    assert discarded.json()["deleted"] == 1, discarded.text

    values_by_image = {
        "i0.png": {"tags": ["night", "urban"], "rating": 4, "mood": "good", "capture_date": "2026-12-10"},
        "i1.png": {"tags": ["day"], "rating": 1, "mood": "bad", "capture_date": "2020-01-01"},
        "i2.png": {"tags": ["night"], "rating": 5, "mood": "good", "capture_date": "2026-12-12"},
        "i3.png": {"tags": ["night"], "mood": "bad"},
        "i4.png": {"tags": ["day"], "mood": "good"},
        "i5.png": {"tags": ["urban"], "rating": 3, "mood": "good", "capture_date": "2026-12-01"},
        "i6.png": {"tags": ["day"], "mood": "bad"},
    }
    for filename, values in values_by_image.items():
        saved = c.put(
            f"/projects/{name}/items/{ids[filename]}/response?set=0", json={"values": values}, headers=owner_h
        )
        assert saved.status_code == 200, saved.text
    meta_by_image = {"i0.png": "north", "i1.png": "south", "i2.png": "north", "i3.png": "south"}
    for filename, site in meta_by_image.items():
        patched = c.patch(
            f"/projects/{name}/items/{ids[filename]}/meta",
            json={"meta": {"site": site, "device": f"cam-{filename[1]}"}},
            headers=owner_h,
        )
        assert patched.status_code == 200, patched.text

    # Comments: i2 has one open thread and one open issue; i1's thread is resolved.
    assert (
        c.post(
            f"/projects/{name}/images/i2.png/comments", json={"body": "Check the edges"}, headers=owner_h
        ).status_code
        == 201
    )
    issue = c.post(
        f"/projects/{name}/images/i2.png/comments",
        json={"body": "Wrong class", "kind": "issue", "category": "wrong_class"},
        headers=mate_h,
    )
    assert issue.status_code == 201, issue.text
    resolved = c.post(f"/projects/{name}/images/i1.png/comments", json={"body": "Fixed now"}, headers=owner_h)
    assert resolved.status_code == 201, resolved.text
    assert (
        c.patch(
            f"/projects/{name}/comments/{resolved.json()['id']}", json={"resolved": True}, headers=owner_h
        ).status_code
        == 200
    )

    # Two submitted passes on i0 with the same box: agreement and accuracy stay 1.0.
    for headers, label in ((owner_h, "car"), (mate_h, "car")):
        made = c.post(f"/projects/{name}/images/i0.png/sets", json={"start": "blank"}, headers=headers)
        assert made.status_code == 201, made.text
        saved_set = c.put(
            f"/projects/{name}/sets/{made.json()['id']}/annotations",
            json={"annotations": [{"label": label, **box}], "submit": True},
            headers=headers,
        )
        assert saved_set.status_code == 200, saved_set.text

    # Active time: owner 10.5 + 20 on i0/i2, mate 5 on i1.
    for headers, filename, seconds in (
        (owner_h, "i0.png", 10.5),
        (owner_h, "i2.png", 20.0),
        (mate_h, "i1.png", 5.0),
    ):
        logged = c.post(
            f"/projects/{name}/images/{filename}/time", json={"seconds": seconds}, headers=headers
        )
        assert logged.status_code == 200, logged.text

    # Deterministic updated_at (and assigned splits, and OCR text on i0) for sort/filter tests.
    from datetime import time, timedelta

    from sqlalchemy import update

    from visiofirm.db.engine import transaction
    from visiofirm.db.tables import annotation, image

    midnight = datetime.combine(datetime.now(UTC).date(), time.min, tzinfo=UTC)
    stamps = {f"i{index}.png": midnight + timedelta(minutes=index + 1) for index in range(7)}
    splits = {"i0.png": "val", "i1.png": "train"}
    with transaction() as conn:
        for filename, moment in stamps.items():
            conn.execute(update(image).where(image.c.id == ids[filename]).values(updated_at=moment))
            conn.execute(
                update(annotation)
                .where(annotation.c.image_id == ids[filename])
                .values(created_at=moment, updated_at=moment)
            )
        for filename, split in splits.items():
            conn.execute(update(image).where(image.c.id == ids[filename]).values(split=split))
        conn.execute(
            update(annotation)
            .where(annotation.c.image_id == ids["i0.png"], annotation.c.confidence.is_(None))
            .values(text="Hello World")
        )
    return {"name": name, "ids": ids}


def _page(client, project: str, **params) -> list[str]:
    response = client.get(f"/projects/{project}/images/page", params={"limit": 100, **params})
    assert response.status_code == 200, response.text
    return [item["filename"] for item in response.json()["items"]]


def _by_filter(client, project: str, tree: dict, **params) -> list[str]:
    response = client.get(
        f"/projects/{project}/images/page", params={"limit": 100, "filter": json.dumps(tree), **params}
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    counts = client.get(
        f"/projects/{project}/images/counts",
        params={
            "filter": json.dumps(tree),
            **{k: v for k, v in params.items() if k not in ("order", "sort")},
        },
    )
    assert counts.status_code == 200, counts.text
    assert counts.json()["matching"] == len(items), "counts and page must agree"
    return sorted(item["filename"] for item in items)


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
    from visiofirm.utils.export_utils import split_images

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


# --------------------------------------------------------- bulk actions
def test_bulk_actions_on_selected_and_all_matching(api):
    c = api["client"]
    owner_h = api["owner_headers"]
    name = "AnBulk"
    made = c.post(
        "/projects",
        json={"name": name, "setup_type": "Bounding Box", "classes": ["car", "dog"], "org": api["org"]},
        headers=owner_h,
    )
    assert made.status_code == 201, made.text
    upload = c.post(
        f"/projects/{name}/images",
        files=[("files", (f"b{index}.png", _png(index + 20), "image/png")) for index in range(4)],
        headers=owner_h,
    )
    assert upload.json()["added"] == 4
    doc = c.get(f"/projects/{name}/schema", headers=owner_h).json()
    doc["fields"] = [
        {"key": "tags", "type": "multi", "options": ["a", "b", "c"], "group": "Tags"},
        {"key": "note", "type": "text"},
    ]
    assert (
        c.put(
            f"/projects/{name}/schema", json={"document": doc, "confirm": True}, headers=owner_h
        ).status_code
        == 200
    )
    box = {"bbox": [1, 1, 10, 10]}
    assert (
        c.put(
            f"/projects/{name}/images/b0.png/annotations",
            json={"annotations": [{"label": "car", **box}]},
            headers=owner_h,
        ).status_code
        == 200
    )
    assert (
        c.put(
            f"/projects/{name}/images/b1.png/annotations",
            json={"annotations": [{"label": "dog", **box}]},
            headers=owner_h,
        ).status_code
        == 200
    )
    assert (
        c.put(
            f"/projects/{name}/images/b2.png/predictions",
            json={
                "predictions": [
                    {"label": "car", **box, "confidence": 0.8},
                    {"label": "dog", **box, "confidence": 0.3},
                ],
                "origin": "model:demo",
            },
            headers=owner_h,
        ).status_code
        == 200
    )
    assert (
        c.put(
            f"/projects/{name}/images/b3.png/predictions",
            json={"predictions": [{"label": "dog", **box, "confidence": 0.4}], "origin": "model:demo"},
            headers=owner_h,
        ).status_code
        == 200
    )

    # Validation: a status action without a stage is refused before any job starts.
    bad = c.post(f"/projects/{name}/images/bulk", json={"action": "status"}, headers=owner_h)
    assert bad.status_code == 422

    # Status on all matching (filter by filename contains b).
    job = _bulk(
        c,
        name,
        {
            "action": "status",
            "stage": "in_review",
            "filter": {"key": "filename", "op": "contains", "value": "b"},
        },
    )
    assert job["state"] == "completed", job
    assert job["result"]["updated"] == 4 and job["counts"]["done"] == 4 and job["counts"]["total"] == 4
    assert _by_filter(c, name, {"key": "stage", "op": "eq", "value": "in_review"}) == [
        "b0.png",
        "b1.png",
        "b2.png",
        "b3.png",
    ]

    # Assign selected images to mate.
    job = _bulk(
        c, name, {"action": "assign", "images": ["b0.png", "b1.png"], "to": [api["mate"]], "kind": "annotate"}
    )
    assert job["state"] == "completed", job
    assert job["result"] == {"images": 2, "tasks": 2}
    page = c.get(f"/projects/{name}/images/page", params={"limit": 20}, headers=owner_h).json()["items"]
    by_name = {item["filename"]: item for item in page}
    assert by_name["b0.png"]["assignees"] and by_name["b0.png"]["assignees"][0]["name"].startswith("Anmate")
    assert by_name["b1.png"]["assignees"] and by_name["b1.png"]["assignees"][0]["name"].startswith("Anmate")
    assert by_name["b2.png"]["assignees"] == []

    # Tag set/add/remove over all four images.
    job = _bulk(
        c,
        name,
        {
            "action": "tag",
            "field": "tags",
            "value": "a",
            "mode": "set",
            "filter": {"key": "filename", "op": "contains", "value": "b"},
        },
    )
    assert job["state"] == "completed" and job["result"] == {"updated": 4, "field": "tags"}, job
    assert _by_filter(c, name, {"key": "tag", "op": "has", "value": "a"}) == [
        "b0.png",
        "b1.png",
        "b2.png",
        "b3.png",
    ]
    job = _bulk(
        c, name, {"action": "tag", "field": "tags", "value": "b", "mode": "add", "images": ["b0.png"]}
    )
    assert job["state"] == "completed", job
    assert _by_filter(c, name, {"key": "tag", "op": "has", "value": "b"}) == ["b0.png"]
    job = _bulk(
        c, name, {"action": "tag", "field": "tags", "value": "a", "mode": "remove", "images": ["b0.png"]}
    )
    assert job["state"] == "completed", job
    assert _by_filter(c, name, {"key": "tag", "op": "has", "value": "a"}) == ["b1.png", "b2.png", "b3.png"]
    assert _by_filter(c, name, {"key": "tag", "op": "has", "value": "b"}) == ["b0.png"]

    # A split name longer than the column allows is refused before starting a job.
    too_long = c.post(
        f"/projects/{name}/images/bulk",
        json={"action": "split", "split": "x" * 17, "images": ["b0.png"]},
        headers=owner_h,
    )
    assert too_long.status_code == 422

    # Split assign and clear.
    job = _bulk(c, name, {"action": "split", "split": "val", "images": ["b0.png", "b1.png"]})
    assert job["state"] == "completed" and job["result"] == {"updated": 2, "split": "val"}, job
    assert _by_filter(c, name, {"key": "split", "op": "eq", "value": "val"}) == ["b0.png", "b1.png"]
    # Export keeps the assigned split.
    job = _bulk(c, name, {"action": "export", "format": "COCO", "images": ["b0.png", "b1.png"]})
    assert job["state"] == "completed", job
    assert job["result"]["images"] == 2 and job["result"]["url"].startswith(
        "/api/v1/projects/AnBulk/exports/"
    )
    archive = c.get(job["result"]["url"].removeprefix("/api/v1/"), headers=owner_h)
    assert archive.status_code == 200 and archive.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(archive.content)) as zipped:
        names = zipped.namelist()
    assert any("/val/" in name for name in names), names
    assert not any("/train/" in name and name.endswith(".png") for name in names), names
    job = _bulk(c, name, {"action": "split", "split": "", "images": ["b0.png", "b1.png"]})
    assert job["state"] == "completed" and job["result"]["split"] is None
    assert _by_filter(c, name, {"key": "split", "op": "exists", "value": True}) == []

    # Flag and flag filter.
    job = _bulk(c, name, {"action": "flag", "reason": "Blurry", "images": ["b1.png"]})
    assert job["state"] == "completed" and job["result"] == {"flagged": 1}, job
    assert _by_filter(c, name, {"key": "flagged", "value": True}) == ["b1.png"]

    # Accept predictions on b2 (>= 0.5) and discard on b3, via filter and selection.
    job = _bulk(
        c,
        name,
        {
            "action": "accept_predictions",
            "min_confidence": 0.5,
            "filter": {"key": "filename", "op": "eq", "value": "b2.png"},
        },
    )
    assert job["state"] == "completed" and job["result"]["accepted"] == 1, job
    job = _bulk(c, name, {"action": "discard_predictions", "images": ["b3.png"]})
    assert job["state"] == "completed" and job["result"]["deleted"] == 1, job
    page = {
        i["filename"]: i
        for i in c.get(f"/projects/{name}/images/page", params={"limit": 20}, headers=owner_h).json()["items"]
    }
    assert page["b2.png"]["objects"] == 1 and page["b2.png"]["predictions"] == 1
    assert page["b3.png"]["predictions"] == 0

    # Delete over all matching: b3 only.
    job = _bulk(c, name, {"action": "delete", "filter": {"key": "filename", "op": "eq", "value": "b3.png"}})
    assert job["state"] == "completed" and job["result"]["deleted"] == 1, job
    assert _by_filter(c, name, {"key": "filename", "op": "contains", "value": "b"}) == [
        "b0.png",
        "b1.png",
        "b2.png",
    ]
    # A missing selected filename fails the job cleanly.
    job = _bulk(c, name, {"action": "split", "split": "val", "images": ["missing.png"]})
    assert job["state"] == "failed" and job["error_code"] == "not_found"


# ---------------------------------------------------------- time & analytics
def test_time_tracking_and_analytics(api, rich):
    c = api["client"]
    p = rich["name"]
    today = datetime.now(UTC).date().isoformat()
    response = c.get(
        f"/projects/{p}/analytics", params={"from": today, "to": today}, headers=api["owner_headers"]
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["project"] == p and data["from_date"] == today and data["by_day"][0]["day"] == today
    owner = next(person for person in data["people"] if person["username"] == api["owner"])
    mate = next(person for person in data["people"] if person["username"] == api["mate"])
    assert owner["images"] == 3 and owner["objects"] == 4, owner
    assert mate["images"] == 3 and mate["objects"] == 3, mate
    assert owner["time_seconds"] == 30.5 and owner["time_per_image"] == 10.17
    assert mate["time_seconds"] == 5.0
    assert owner["predictions_accepted"] == 1 and owner["predictions_rejected"] == 1
    assert owner["accept_rate"] == 0.5
    assert owner["reviews_accepted"] == 2 and owner["reviews_rejected"] == 0
    assert mate["reviews_accepted"] == 2 and mate["reviews_rejected"] == 1
    assert owner["agreement"] == 1.0 and owner["accuracy"] == 1.0
    assert mate["agreement"] == 1.0 and mate["accuracy"] == 1.0

    totals = data["totals"]
    assert totals["images"] == 7 and totals["annotated_images"] == 5 and totals["reviewed_images"] == 4
    assert totals["objects"] == 7
    assert totals["time_seconds"] == 35.5 and totals["time_per_image"] == 7.1
    assert totals["predictions_accepted"] == 1 and totals["predictions_rejected"] == 1
    assert totals["accept_rate"] == 0.5 and totals["agreement"] == 1.0
    day = data["by_day"][0]
    assert day["images"] == 5 and day["objects"] == 5 and day["time_seconds"] == 35.5
    assert day["reviewed"] == 4 and day["predictions_accepted"] == 1 and day["predictions_rejected"] == 1

    csv_response = c.get(f"/projects/{p}/analytics", params={"from": today, "to": today, "format": "csv"})
    assert csv_response.status_code == 200 and csv_response.headers["content-type"].startswith("text/csv")
    lines = csv_response.text.strip().splitlines()
    assert lines[0].startswith("section,name,username,day,images,objects,time_seconds")
    assert any(line.startswith("total,") for line in lines)
    assert any(line.startswith("person,") and api["owner"] in line for line in lines)
    assert any(line.startswith("day,,,") and today in line for line in lines)
    bad_range = c.get(f"/projects/{p}/analytics", params={"from": "2026-01-02", "to": "2026-01-01"})
    assert bad_range.status_code == 400

    # Time reporting validates the seconds and the image.
    assert c.post(f"/projects/{p}/images/i0.png/time", json={"seconds": 0}).status_code == 422
    assert c.post(f"/projects/{p}/images/i0.png/time", json={"seconds": 999999}).status_code == 422
    assert c.post(f"/projects/{p}/images/nope.png/time", json={"seconds": 5}).status_code == 404
    recorded = c.post(
        f"/projects/{p}/images/i0.png/time", json={"seconds": 2.25}, headers=api["mate_headers"]
    )
    assert recorded.status_code == 200, recorded.text
    assert recorded.json() == {"image": "i0.png", "recorded": 2.25, "total": 2.25}
    again = c.post(f"/projects/{p}/images/i0.png/time", json={"seconds": 1.75}, headers=api["mate_headers"])
    assert again.json()["total"] == 4.0


def test_an_empty_submitted_pass_counts_as_work(api):
    c = api["client"]
    owner_h = api["owner_headers"]
    name = "AnEmptyPass"
    made = c.post(
        "/projects",
        json={"name": name, "setup_type": "Bounding Box", "classes": ["car"], "org": api["org"]},
        headers=owner_h,
    )
    assert made.status_code == 201, made.text
    uploaded = c.post(
        f"/projects/{name}/images",
        files=[("files", ("e0.png", _png(77), "image/png"))],
        headers=owner_h,
    )
    assert uploaded.status_code in (200, 201), uploaded.text
    created = c.post(f"/projects/{name}/images/e0.png/sets", json={"start": "blank"}, headers=owner_h)
    assert created.status_code == 201, created.text
    saved = c.put(
        f"/projects/{name}/sets/{created.json()['id']}/annotations",
        json={"annotations": [], "submit": True},
        headers=owner_h,
    )
    assert saved.status_code == 200, saved.text
    today = datetime.now(UTC).date().isoformat()
    data = c.get(f"/projects/{name}/analytics", params={"from": today, "to": today}, headers=owner_h).json()
    assert data["totals"]["annotated_images"] == 1 and data["totals"]["objects"] == 0
    person = next(p for p in data["people"] if p["username"] == api["owner"])
    assert person["images"] == 1 and person["objects"] == 0 and person["accuracy"] is None


def test_admin_usage_gains_time_and_accuracy(api, rich):
    c = api["client"]
    from visiofirm.admin import admins, set_admins
    from visiofirm.models.user import get_user_by_username

    owner_id = get_user_by_username(api["owner"]).id
    before = admins()
    set_admins([owner_id])
    try:
        usage = c.get("/admin/usage", params={"days": 7}, headers=api["owner_headers"])
        assert usage.status_code == 200, usage.text
        body = usage.json()
        assert body["series"] and "seconds" in body["series"][-1] and "accuracy" in body["series"][-1]
        assert any(entry["seconds"] >= 35.5 for entry in body["series"])
        assert "rejected" in body["by_org"][0] and "accuracy" in body["by_org"][0]
        assert any(org["seconds"] >= 35.5 for org in body["by_org"])
    finally:
        set_admins(before)


# ----------------------------------------------------- SDK and agent tools
def test_agent_tools_query_bulk_analytics(api, rich):
    c = api["client"]
    p = rich["name"]
    tools = {tool["name"] for tool in c.get("/agent/tools").json()}
    assert {"query_images", "bulk_images", "project_analytics", "log_time"} <= tools

    def call(name, **arguments):
        response = c.post(f"/agent/tools/{name}", json={"arguments": arguments}, headers=api["owner_headers"])
        assert response.status_code == 200, response.text
        payload = response.json()
        if payload.get("structuredContent") is not None:
            return payload["structuredContent"]
        return json.loads(payload["content"][0]["text"])

    data = call(
        "query_images",
        project=p,
        filter={
            "op": "and",
            "rules": [{"key": "class", "value": "car"}, {"key": "confidence", "op": "gte", "value": 0.5}],
        },
        order="-uncertainty",
    )
    assert data["total"] == 1 and data["items"][0]["image"] == "i3.png"

    logged_data = call("log_time", project=p, image="i4.png", seconds=4.5)
    assert logged_data["recorded"] == 4.5

    analytics_data = call("project_analytics", project=p, days=7)
    assert analytics_data["project"] == p and analytics_data["people"]

    # Bulk on a separate small project; destructive actions need confirm.
    name = "AnTools"
    made = c.post(
        "/projects",
        json={"name": name, "setup_type": "Bounding Box", "classes": ["car"], "org": api["org"]},
        headers=api["owner_headers"],
    )
    assert made.status_code == 201, made.text
    uploaded_tool = c.post(
        f"/projects/{name}/images",
        files=[("files", ("t0.png", _png(90), "image/png"))],
        headers=api["owner_headers"],
    )
    assert uploaded_tool.status_code in (200, 201), uploaded_tool.text
    dry_data = call("bulk_images", project=name, action="delete", images=["t0.png"])
    assert dry_data["requires_confirmation"] is True and dry_data["would_affect"] == 1
    assert c.get(f"/projects/{name}/images/counts", headers=api["owner_headers"]).json()["total"] == 1
    started = call("bulk_images", project=name, action="split", split="test", images=["t0.png"])
    job_id = started["job_id"]
    finished = _wait_job(c, job_id)
    assert finished["state"] == "completed"
    assert _by_filter(c, name, {"key": "split", "op": "eq", "value": "test"}) == ["t0.png"]


def _live_server():
    import socket
    import threading

    import httpx
    import uvicorn

    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    username = f"ansdk{uuid.uuid4().hex[:6]}"
    create_user("Sdk", "Analytics", username, f"{username}@sdk.test", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(username).id)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    live = uvicorn.Server(
        uvicorn.Config(visiofirm.create_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=live.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/api/v1/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    return live, thread, url, key


def test_sdk_sync_and_async_analytics(tmp_path):
    import asyncio

    from visiofirm import AsyncClient, Client

    live, thread, url, key = _live_server()
    try:
        vf = Client(url, api_key=key)
        folder = tmp_path / "imgs"
        folder.mkdir()
        for index in range(3):
            (folder / f"s{index}.png").write_bytes(_png(50 + index))
        project = vf.create_project(
            f"AnSdk{uuid.uuid4().hex[:5]}", setup_type="Bounding Box", classes=["car"], files=[folder]
        )
        assert project.image_counts().total == 3
        images = project.images(
            where={"filter": {"key": "filename", "op": "contains", "value": "s"}}, order="-updated"
        ).list()
        assert len(images) == 3
        job = project.bulk("split", split="val", filter={"key": "filename", "op": "contains", "value": "s1"})
        status = job.wait(timeout=20)
        assert status.state == "completed" and status.result["updated"] == 1
        assert [image.split for image in project.images(where={"split": "val"}).list()] == ["val"]
        logged = project.log_time("s0.png", 12.5)
        assert logged.recorded == 12.5 and logged.total == 12.5
        analytics = project.analytics(days=7)
        assert analytics.project == project.name and analytics.totals.time_seconds == 12.5
        assert any(person.time_seconds == 12.5 for person in analytics.people)
        csv_text = project.analytics(days=7, format="csv")
        assert isinstance(csv_text, str) and csv_text.startswith("section,")

        async def async_checks():
            async with AsyncClient(url, api_key=key) as client:
                ap = await client.project(project.name)
                found = await ap.images(where={"split": "val"}).list()
                assert [image.filename for image in found] == ["s1.png"]
                ajob = await ap.bulk("split", split="test", images=["s2.png"])
                astatus = await ajob.wait(timeout=20)
                assert astatus.state == "completed"
                alogged = await ap.log_time("s1.png", 4.0)
                assert alogged.recorded == 4.0
                astats = await ap.analytics(days=7)
                assert astats.totals.time_seconds == 16.5
                acsv = await ap.analytics(days=7, format="csv")
                assert isinstance(acsv, str) and "total," in acsv

        asyncio.run(async_checks())
        vf.close()
    finally:
        live.should_exit = True
        thread.join(timeout=10)
