"""Two accounts of one organisation on the real app, and a project with every filterable feature."""

from __future__ import annotations

import io
import json
import time
import uuid
from datetime import UTC, datetime

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image


def _png(seed: int, width: int = 64, height: int = 48) -> bytes:
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (height, width, 3), dtype=np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def api():
    import visiofirm
    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db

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


def _rich_images(api, name: str) -> dict[str, int]:
    """The project and its seven pictures of several sizes; the id of each by filename."""
    c = api["client"]
    owner_h = api["owner_headers"]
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
    return ids


def _rich_schema(api, name: str) -> None:
    """Attributes on both classes, four fields and two columns."""
    c = api["client"]
    owner_h = api["owner_headers"]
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


def _rich_objects(api, name: str) -> None:
    """Annotations by both accounts, and predictions of which one is accepted and one discarded."""
    c = api["client"]
    owner_h = api["owner_headers"]
    mate_h = api["mate_headers"]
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


def _rich_values(api, name: str, ids: dict[str, int]) -> None:
    """An answer on every picture and a site on four of them."""
    c = api["client"]
    owner_h = api["owner_headers"]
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


def _rich_work(api, name: str) -> None:
    """Comments, two submitted passes on one picture, and active time."""
    c = api["client"]
    owner_h = api["owner_headers"]
    mate_h = api["mate_headers"]
    box = {"bbox": [1, 1, 10, 10]}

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


def _rich_stamps(ids: dict[str, int]) -> None:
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


@pytest.fixture(scope="module")
def rich(api):
    """One project with every filterable feature, read-only for the filter/sort/analytics tests."""
    name = f"AnRich{uuid.uuid4().hex[:6]}"
    ids = _rich_images(api, name)
    _rich_schema(api, name)
    _rich_objects(api, name)
    _rich_values(api, name, ids)
    _rich_work(api, name)
    _rich_stamps(ids)
    return {"name": name, "ids": ids}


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
