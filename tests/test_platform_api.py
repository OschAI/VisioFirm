"""The agent-facing API: ETags, predictions, single edits, scoped accept,
class edits, image queries, rendering, flags, the guide, long-polled jobs and dry runs.

In-process (TestClient), so it runs in the fast suite; nothing here loads a
model. Detection and segmentation are exercised in the e2e run.
"""

from __future__ import annotations

import io

import platform_fixtures
import pytest
from PIL import Image
from platform_fixtures import _png, box

client = platform_fixtures.client
project = platform_fixtures.project


def test_etag_and_if_match(client, project):
    page = client.get(f"/projects/{project}/images/p0.png/annotations")
    tag = page.headers["etag"]
    assert page.json()["etag"] == tag
    saved = client.put(
        f"/projects/{project}/images/p0.png/annotations",
        json={"annotations": [box("car", 10, 10)]},
        headers={"If-Match": tag},
    )
    assert saved.status_code == 200 and saved.json()["etag"] != tag
    stale = client.put(
        f"/projects/{project}/images/p0.png/annotations",
        json={"annotations": [box("van", 10, 10)]},
        headers={"If-Match": tag},
    )
    assert stale.status_code == 412 and stale.json()["error"] == "stale"
    rows = client.get(f"/projects/{project}/images/p0.png/annotations").json()["annotations"]
    assert [r["label"] for r in rows] == ["car"] and rows[0]["origin"] == "human"


def test_predictions_never_touch_human_work(client, project):
    put = client.put(
        f"/projects/{project}/images/p0.png/predictions",
        json={
            "predictions": [box("person", 100, 50, confidence=0.4), box("van", 150, 80)],
            "origin": "model:test",
        },
    )
    assert put.status_code == 200 and put.json()["saved"] == 2
    page = client.get(f"/projects/{project}/images/p0.png/annotations").json()
    assert [a["label"] for a in page["annotations"]] == ["car"]
    assert sorted((p["label"], p["confidence"], p["origin"]) for p in page["predictions"]) == [
        ("person", 0.4, "model:test"),
        ("van", 1.0, "model:test"),
    ]


def test_patch_and_delete_one_annotation(client, project):
    page = client.get(f"/projects/{project}/images/p0.png/annotations").json()
    car = page["annotations"][0]
    patched = client.patch(
        f"/projects/{project}/annotations/{car['id']}", json={"label": "van", "bbox": [12, 12, 50, 30]}
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["id"] == car["id"] and patched.json()["label"] == "van"
    assert patched.json()["bbox"] == [12, 12, 50, 30]
    assert (
        client.patch(f"/projects/{project}/annotations/{car['id']}", json={"colour": "red"}).status_code
        == 422
    )
    stale = client.patch(
        f"/projects/{project}/annotations/{car['id']}",
        json={"label": "car"},
        headers={"If-Match": page["etag"]},
    )
    assert stale.status_code == 412
    person = next(p for p in page["predictions"] if p["label"] == "person")
    assert client.delete(f"/projects/{project}/annotations/{person['id']}").json()["label"] == "person"
    assert client.delete(f"/projects/{project}/annotations/{person['id']}").status_code == 404


def test_scoped_accept_and_discard_with_dry_runs(client, project):
    for name in ("p1.png", "p2.png"):
        client.put(
            f"/projects/{project}/images/{name}/predictions",
            json={"predictions": [box("car", 5, 5, confidence=0.9), box("person", 60, 60, confidence=0.2)]},
        )
    dry = client.post(
        f"/projects/{project}/predictions/accept",
        json={"images": ["p1.png"], "min_confidence": 0.5, "dry_run": True},
    ).json()
    assert dry == {"accepted": 0, "dry_run": True, "would_accept": 1}
    done = client.post(
        f"/projects/{project}/predictions/accept", json={"images": ["p1.png"], "min_confidence": 0.5}
    )
    assert done.json()["accepted"] == 1
    p2 = client.get(f"/projects/{project}/images/p2.png/annotations").json()
    assert len(p2["predictions"]) == 2 and not p2["annotations"]
    low = client.delete(
        f"/projects/{project}/predictions", params={"max_confidence": 0.3, "dry_run": True}
    ).json()
    assert low["dry_run"] and low["would_delete"] == 2  # p1 and p2 each have a 0.2 person
    assert (
        client.delete(
            f"/projects/{project}/predictions", params={"image": "p2.png", "max_confidence": 0.3}
        ).json()["deleted"]
        == 1
    )
    one = client.get(f"/projects/{project}/images/p2.png/annotations").json()["predictions"][0]
    accepted = client.post(f"/projects/{project}/predictions/accept", json={"annotation_ids": [one["id"]]})
    assert accepted.json()["accepted"] == 1


def test_image_queries_and_sampling(client, project):
    q = lambda **p: {i["filename"] for i in client.get(f"/projects/{project}/images", params=p).json()}  # noqa: E731
    assert q(annotated="true") == {"p0.png", "p1.png", "p2.png"}
    assert q(has_class="person") == {"p1.png"}
    assert q(max_confidence=0.3) == {"p1.png"}
    assert q(min_boxes=2) == {"p0.png", "p1.png"}
    assert q(annotated="false", predicted="false") == {"p3.png", "p4.png", "p5.png"}
    assert q(origin="model:*") == {"p0.png", "p1.png", "p2.png"}
    sample = client.get(f"/projects/{project}/images", params={"random": 3, "seed": 7}).json()
    again = client.get(f"/projects/{project}/images", params={"random": 3, "seed": 7}).json()
    assert len(sample) == 3 and sample == again


def test_render_draws_numbered_boxes(client, project):
    response = client.get(f"/projects/{project}/images/p0.png/render", params={"max_side": 150})
    assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"
    picture = Image.open(io.BytesIO(response.content))
    assert max(picture.size) == 150
    assert float(response.headers["x-render-scale"]) == pytest.approx(0.5)
    plain = client.get(
        f"/projects/{project}/images/p0.png/render", params={"max_side": 150, "overlay": "none"}
    )
    assert plain.content != response.content
    cropped = client.get(f"/projects/{project}/images/p0.png/render", params={"crop": "0,0,100,80"})
    assert Image.open(io.BytesIO(cropped.content)).size == (100, 80)


def test_flags(client, project):
    raised = client.post(
        f"/projects/{project}/images/p3.png/flags", json={"reason": "Is that a van or a truck?"}
    )
    assert raised.status_code == 201 and raised.json()["image"] == "p3.png"
    flagged = client.get(f"/projects/{project}/images", params={"flagged": "true"}).json()
    assert [i["filename"] for i in flagged] == ["p3.png"]
    assert len(client.get(f"/projects/{project}/flags").json()) == 1
    resolved = client.post(
        f"/projects/{project}/flags/{raised.json()['id']}/resolve", json={"resolution": "truck"}
    )
    assert resolved.json()["resolution"] == "truck"
    assert client.get(f"/projects/{project}/flags").json() == []


def test_guide(client, project):
    assert client.get(f"/projects/{project}/guide").json()["guide"] == ""
    client.put(f"/projects/{project}/guide", json={"guide": "A van has no windows at the back."})
    assert "van" in client.get(f"/projects/{project}/guide").json()["guide"]


def test_class_rename_merge_delete(client, project):
    dry = client.post(
        f"/projects/{project}/classes/van/rename", json={"new_name": "minivan", "dry_run": True}
    ).json()
    assert dry["dry_run"] and dry["changed"] >= 1 and "van" in dry["classes"]
    renamed = client.post(f"/projects/{project}/classes/van/rename", json={"new_name": "minivan"}).json()
    assert "minivan" in renamed["classes"] and "van" not in renamed["classes"]
    merged = client.post(
        f"/projects/{project}/classes/merge", json={"sources": ["minivan"], "target": "car"}
    ).json()
    assert merged["changed"] >= 1 and "minivan" not in merged["classes"]
    client.post(f"/projects/{project}/classes", json={"classes": ["bike"]})
    refused = client.delete(f"/projects/{project}/classes/car")
    assert refused.status_code == 400
    assert client.delete(f"/projects/{project}/classes/bike").json()["classes"] == ["car", "person"]


def test_long_polled_job(client):
    import time

    from visiofirm.accounts.user import get_user_by_username
    from visiofirm.core.actor import Actor, acting_as

    with acting_as(Actor(user_id=get_user_by_username("platuser").id)):
        job = client.app.state.jobs.submit(
            "test", "test:sleep", lambda handle: time.sleep(0.6) or {"slept": 1}
        )
    started = time.monotonic()
    done = client.get(f"/jobs/{job.id}", params={"wait": 10}).json()
    assert done["state"] == "completed" and done["result"] == {"slept": 1}
    assert time.monotonic() - started < 5


def test_only_the_submitter_sees_a_job(client):
    import threading

    from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username
    from visiofirm.core.actor import Actor, acting_as

    release = threading.Event()
    with acting_as(Actor(user_id=get_user_by_username("platuser").id)):
        job = client.app.state.jobs.submit("test", "test:mine", lambda handle: release.wait(10))
    try:
        create_user("Some", "One", "platother", "platother@test.local", "pw", "acme")
        other = {"Authorization": f"Bearer {generate_api_key(get_user_by_username('platother').id)}"}
        assert client.get(f"/jobs/{job.id}", headers=other).status_code == 404
        assert client.delete(f"/jobs/{job.id}", headers=other).status_code == 404
        assert job.id not in [j["id"] for j in client.get("/jobs", headers=other).json()]
        assert job.id in [j["id"] for j in client.get("/jobs").json()]
        assert client.get(f"/jobs/{job.id}").json()["state"] in ("pending", "running")
    finally:
        release.set()


def test_dry_run_destructive_endpoints(client, project):
    images = client.request(
        "DELETE", f"/projects/{project}/images", json={"images": ["p5.png"], "dry_run": True}
    ).json()
    assert images == {"deleted": 0, "dry_run": True, "would_delete": 1}
    rows = client.request("DELETE", f"/projects/{project}/annotations", params={"dry_run": True}).json()
    assert rows["dry_run"] and rows["would_delete"] >= 1
    assert len(client.get(f"/projects/{project}/images").json()) == 6


def test_the_core_has_no_licence_routes():
    from fastapi.routing import APIRoute

    from visiofirm.api.v1 import router

    assert not [r.path for r in router.routes if isinstance(r, APIRoute) and r.path.startswith("/license")]


def test_schema_matches_migrations():
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from visiofirm.db.engine import get_engine
    from visiofirm.db.tables import metadata

    with get_engine().connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), metadata) == []


def test_the_ocr_tools_run(client, monkeypatch):
    # OCR tools, on an OCR project with a stub engine (nothing leaves the machine).
    from fake_models import FakeReader, read_with

    class _EmptyOcr(FakeReader):
        def read(self, image, *, languages, granularity):
            return []

    read_with(monkeypatch, _EmptyOcr())
    made = client.post(
        "/projects", json={"name": "EveryOcr", "setup_type": "Text Recognition (OCR)", "classes": []}
    )
    ocr_name = made.json()["name"]
    client.post(f"/projects/{ocr_name}/images", files=[("files", ("o0.png", _png(60), "image/png"))])
    client.put(
        f"/projects/{ocr_name}/images/o0.png/annotations",
        json={
            "annotations": [{"label": "text", "bbox": [1, 2, 20, 10], "text": "60606", "reading_order": 1}]
        },
    )
    annotation_id = client.get(f"/projects/{ocr_name}/images/o0.png/annotations").json()["annotations"][0][
        "id"
    ]

    def call_ocr(tool, **arguments):
        out = client.post(
            f"/agent/tools/{tool}", json={"arguments": {"project": ocr_name, **arguments}}
        ).json()
        assert not out["isError"], (tool, out["content"][0]["text"])
        return out["structuredContent"]

    assert call_ocr("read_text", image="o0.png")["text"] == ""
    assert call_ocr("ocr_region", image="o0.png", region={"bbox": [1, 2, 20, 10]})["regions"] == []
    assert call_ocr("search_text", q="60606")["total"] == 1
    assert call_ocr("set_reading_order", image="o0.png", annotation_ids=[annotation_id])["updated"] == 1
    client.delete(f"/projects/{ocr_name}")


def test_bulk_and_class_scoped_changes(client):
    """Several boxes on one image, or one class across images, in one call:
    reject the person predictions, accept only the cars, turn trucks into
    buses, delete two chosen boxes."""
    name = client.post(
        "/projects",
        json={"name": "Bulk", "setup_type": "Bounding Box", "classes": ["car", "person", "bus", "truck"]},
    ).json()["name"]
    client.post(
        f"/projects/{name}/images",
        files=[("files", (f"b{i}.png", _png(70 + i), "image/png")) for i in range(3)],
    )
    url = f"/projects/{name}"
    client.put(
        f"{url}/images/b0.png/predictions",
        json={
            "predictions": [
                box("car", 5, 5, confidence=0.9),
                box("car", 50, 5, confidence=0.5),
                box("person", 5, 50, confidence=0.8),
                box("truck", 50, 50, confidence=0.7),
            ]
        },
    )
    client.put(
        f"{url}/images/b1.png/predictions",
        json={
            "predictions": [
                box("person", 5, 5, confidence=0.6),
                box("person", 50, 5, confidence=0.4),
                box("bus", 5, 50, confidence=0.9),
            ]
        },
    )
    client.put(
        f"{url}/images/b2.png/annotations",
        json={"annotations": [box("car", 5, 5), box("person", 50, 5), box("person", 5, 50)]},
    )

    def rows(image, part):
        return client.get(f"{url}/images/{image}/annotations").json()[part]

    # Reject one class: everywhere (dry run), then on one image.
    assert (
        client.delete(f"{url}/predictions", params={"class": "person", "dry_run": True}).json()[
            "would_delete"
        ]
        == 3
    )
    assert (
        client.delete(f"{url}/predictions", params={"class": "person", "image": "b1.png"}).json()["deleted"]
        == 2
    )
    assert [r["label"] for r in rows("b1.png", "predictions")] == ["bus"]
    assert "person" in [r["label"] for r in rows("b0.png", "predictions")]
    # Accept one class only.
    assert (
        client.post(f"{url}/predictions/accept", json={"min_confidence": 0, "classes": ["car"]}).json()[
            "accepted"
        ]
        == 2
    )
    assert sorted(r["label"] for r in rows("b0.png", "predictions")) == ["person", "truck"]
    # Relabel one class, previewed per class first.
    preview = client.post(
        f"{url}/annotations/relabel", json={"classes": ["truck"], "to": "bus", "dry_run": True}
    ).json()
    assert (
        preview["would_change"] == 1
        and preview["by_class"] == {"truck": 1}
        and preview["images"] == ["b0.png"]
    )
    assert (
        client.post(f"{url}/annotations/relabel", json={"classes": ["truck"], "to": "bus"}).json()["changed"]
        == 1
    )
    assert "bus" in [r["label"] for r in rows("b0.png", "predictions")]
    unknown = client.post(f"{url}/annotations/relabel", json={"classes": ["bus"], "to": "van"})
    assert 400 <= unknown.status_code < 500 and "class" in unknown.text
    # Several chosen boxes on one image.
    people = [r["id"] for r in rows("b2.png", "annotations") if r["label"] == "person"]
    preview = client.post(
        f"{url}/annotations/delete", json={"annotation_ids": people, "dry_run": True}
    ).json()
    assert preview == {
        "changed": 0,
        "dry_run": True,
        "would_change": 2,
        "by_class": {"person": 2},
        "images": ["b2.png"],
    }
    assert client.post(f"{url}/annotations/delete", json={"annotation_ids": people}).json()["changed"] == 2
    assert [r["label"] for r in rows("b2.png", "annotations")] == ["car"]
    # Accepted annotations of a class, leaving predictions alone.
    gone = client.post(f"{url}/annotations/delete", json={"classes": ["car"], "kind": "annotations"}).json()
    assert gone["changed"] == 3 and gone["images"] == ["b0.png", "b2.png"]
    assert rows("b2.png", "annotations") == [] and len(rows("b0.png", "predictions")) == 2

    # The same through the agent tools, and the whole session undone.
    session = client.post("/agent/sessions", json={"project": name, "channel": "mcp", "title": "bulk"}).json()
    client.headers["X-VisioFirm-Agent-Session"] = session["id"]
    try:

        def call(tool, **arguments):
            return client.post(
                f"/agent/tools/{tool}", json={"arguments": {"project": name, **arguments}}
            ).json()

        assert call("delete_annotations")["isError"]  # a filter is required
        listed = {t["name"]: t for t in client.get("/agent/tools").json()}
        assert listed["delete_annotations"]["destructive"] and listed["relabel_annotations"]["destructive"]
        assert "classes" in listed["discard_predictions"]["input_schema"]["properties"]
        preview = call("discard_predictions", classes=["bus"])["structuredContent"]
        assert preview["dry_run"] and preview["would_delete"] == 2
        assert call("discard_predictions", classes=["bus"], confirm=True)["structuredContent"]["deleted"] == 2
        assert [r["label"] for r in rows("b0.png", "predictions")] == ["person"]
        assert len(call("undo_my_session", confirm=True)["structuredContent"]["restored"]) == 2
        assert sorted(r["label"] for r in rows("b0.png", "predictions")) == ["bus", "person"]
    finally:
        client.headers.pop("X-VisioFirm-Agent-Session", None)


def test_accept_and_discard_record_decisions(client, project):
    from sqlalchemy import select

    from visiofirm.db.engine import connection
    from visiofirm.db.tables import prediction_decision

    name = client.post(
        "/projects", json={"name": "Decisions", "setup_type": "Bounding Box", "classes": ["car", "van"]}
    ).json()["name"]
    client.post(f"/projects/{name}/images", files=[("files", ("d0.png", _png(40), "image/png"))])
    put = client.put(
        f"/projects/{name}/images/d0.png/predictions",
        json={"predictions": [box("car", 5, 5, confidence=0.9), box("van", 60, 60, confidence=0.4)]},
    )
    assert put.status_code == 200, put.text
    assert (
        client.post(f"/projects/{name}/predictions/accept", json={"min_confidence": 0.8}).json()["accepted"]
        == 1
    )
    assert client.delete(f"/projects/{name}/predictions").status_code == 200
    with connection() as conn:
        rows = conn.execute(
            select(
                prediction_decision.c.label, prediction_decision.c.accepted, prediction_decision.c.origin
            ).where(prediction_decision.c.project_id.in_(select_project_id(name)))
        ).all()
    assert sorted((r.label, r.accepted) for r in rows) == [("car", True), ("van", False)]


def select_project_id(name):
    from sqlalchemy import select

    from visiofirm.db.tables import project

    return select(project.c.id).where(project.c.name == name)
