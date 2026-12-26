"""The batch write is one transaction: a failure anywhere leaves every image as it was."""

from __future__ import annotations

import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from typing import Any

import batch_fixtures
import pytest
from batch_fixtures import BUS, CAR, _repo, _saves, _state
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select

from visiofirm.config import get_settings
from visiofirm.db import annotation_scope, predictions
from visiofirm.db.columns import stored
from visiofirm.db.engine import after_commit, atomic, connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import users
from visiofirm.schemas import BulkRequest
from visiofirm.services import bulk, columns
from visiofirm.services.annotating import proposals
from visiofirm.services.jobs import Job, JobHandle
from visiofirm.services.versions import branches, committing, merging, reading

client = batch_fixtures.client
project = batch_fixtures.project
heard = batch_fixtures.heard


def test_a_refused_image_leaves_the_whole_batch_unwritten(
    client: TestClient, project: str, heard: list[str]
) -> None:
    before = _state(client, project)
    heard.clear()
    refused = client.post(
        f"/projects/{project}/annotations/batch",
        # Only saving finds that the approved bus lacks its line, after i0 and i1 were written.
        json={
            "annotations": {"i0.png": [], "i1.png": [CAR], "i2.png": [{**BUS, "confidence": None}]},
            "predictions": {"i1.png": [BUS]},
        },
    )
    assert refused.status_code == 400, refused.text
    assert _state(client, project) == before
    assert heard == []


def test_a_crash_in_the_predictions_takes_the_annotations_back(
    client: TestClient, project: str, heard: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _state(client, project)
    heard.clear()
    put = predictions.Predictions.put
    written: list[int] = []

    def failing(self: predictions.Predictions, *args: object, **kwargs: object) -> int:
        written.append(put(self, *args, **kwargs))  # type: ignore[arg-type]
        raise RuntimeError("the disk is full")

    monkeypatch.setattr(predictions.Predictions, "put", failing)
    body = {"annotations": {"i0.png": [CAR]}, "predictions": {"i1.png": [BUS], "i2.png": [BUS]}}
    assert client.post(f"/projects/{project}/annotations/batch", json=body).status_code == 500
    assert written == [2] and _state(client, project) == before and heard == []

    monkeypatch.undo()
    stored = client.post(f"/projects/{project}/annotations/batch", json=body)
    assert stored.json() == {"images": 3, "annotations": 1, "predictions": 2}
    assert heard.count("annotations.saved") == 1 and heard.count("predictions.written") == 2
    assert [len(page["predictions"]) for page in _state(client, project)[0]] == [0, 1, 1]  # type: ignore[index,union-attr]


def test_atomic_joins_what_runs_inside_it(client: TestClient) -> None:
    def company() -> str:
        with connection() as conn:
            return conn.execute(users.select().order_by(users.c.id)).mappings().first()["company"]  # type: ignore[index]

    def rename(to: str) -> None:
        with transaction() as conn:
            conn.execute(users.update().values(company=to))

    ran: list[str] = []
    original = company()
    with pytest.raises(RuntimeError), atomic():
        rename("first")
        after_commit(lambda: ran.append("never"))
        assert company() == "first"  # reads see what the block wrote
        raise RuntimeError("stop")
    assert company() == original and ran == []

    with atomic():
        rename("kept")
        with pytest.raises(RuntimeError), transaction() as conn:
            conn.execute(users.update().values(company="undone"))
            raise RuntimeError("only this part")
        with atomic():
            after_commit(lambda: ran.append("joined"))
        assert ran == []
    assert company() == "kept" and ran == ["joined"]
    after_commit(lambda: ran.append("now"))
    assert ran == ["joined", "now"]
    rename(original)


def test_counts_follow_a_batch_and_a_merge(client: TestClient, project: str) -> None:
    schema = client.get(f"/projects/{project}/schema").json()
    source = {"type": "count", "task": schema["tasks"][0]["key"], "class": "car"}
    schema["columns"] = [{"key": "cars", "name": "Cars", "source": source, "format": "number"}]
    stored = client.put(f"/projects/{project}/schema", json={"document": schema, "confirm": True})
    assert stored.status_code == 200, stored.text

    def cars() -> list[float | None]:
        page = client.get(f"/projects/{project}/images/page", params={"columns": "cars"}).json()
        return [image["columns"]["cars"]["num"] for image in page["items"]]

    batch = {"annotations": {"i0.png": [CAR], "i1.png": [CAR, CAR | {"bbox": [9, 9, 4, 4]}], "i2.png": [CAR]}}
    assert client.post(f"/projects/{project}/annotations/batch", json=batch).status_code == 200
    assert cars() == [1, 2, 1]

    repo = ProjectRepository.open(get_settings().projects_dir / project)
    committing.commit(repo, "labels")
    branches.create_branch(repo, "fix")
    image_id = repo.images.ids_named(["i1.png"])["i1.png"]
    branches.write_branch(repo, "fix", image_id, repo.annotations.of_image(image_id, predictions=False)[:1])
    committing.commit(repo, "one car", branch="fix")
    merged = merging.merge(repo, "fix")
    assert merged["images_applied"] == 1 and cars() == [1, 1, 1]
    assert reading.uncommitted(repo) == 0


def test_a_recompute_keeps_the_counts_of_a_save_made_meanwhile(
    client: TestClient, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A save that comes after the recompute read the objects, and before it stored their counts."""
    source = {"type": "count", "task": "box", "class": "car"}
    column = {"key": "cars", "name": "Cars", "source": source, "format": "number"}
    assert client.post(f"/projects/{project}/columns", json=column).status_code == 201

    def cars() -> list[float | None]:
        page = client.get(f"/projects/{project}/images/page", params={"columns": "cars"}).json()
        return [image["columns"].get("cars", {}).get("num") for image in page["items"]]

    deadline = time.monotonic() + 20
    while cars() != [2, 0, 0]:  # the job that adding the column started
        assert time.monotonic() < deadline, cars()
        time.sleep(0.02)
    read = stored.read_items
    batch = {"annotations": {"i0.png": [CAR], "i1.png": [CAR, CAR | {"bbox": [9, 9, 4, 4]}], "i2.png": [CAR]}}
    saves: list[Future[Response]] = []

    with ThreadPoolExecutor(1) as other:

        def read_then_save(*args: Any) -> object:
            found = read(*args)
            if not saves:
                saves.append(other.submit(client.post, f"/projects/{project}/annotations/batch", json=batch))
                wait(saves, timeout=1.5)  # it gets through, or waits for the recompute
            return found

        monkeypatch.setattr(stored, "read_items", read_then_save)
        columns.recompute_all(_repo(project), keys=["cars"])
        assert saves[0].result(timeout=30).status_code == 200
    assert cars() == [1, 2, 1]


def test_a_batch_logs_each_image_once_and_nothing_when_undone(
    client: TestClient, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(project)
    assert (before := _saves(repo)) == {"i0.png": [("approved", 2)]}
    logged: list[dict[str, list[tuple[str, int]]]] = []

    def failing(self: predictions.Predictions, *args: object, **kwargs: object) -> int:
        logged.append(_saves(repo))
        raise RuntimeError("the disk is full")

    body = {
        "annotations": {"i0.png": [CAR], "i1.png": [CAR, CAR | {"bbox": [9, 9, 4, 4]}]},
        "predictions": {"i1.png": [BUS], "i2.png": [BUS]},
    }
    with monkeypatch.context() as patched:
        patched.setattr(predictions.Predictions, "put", failing)
        assert client.post(f"/projects/{project}/annotations/batch", json=body).status_code == 500
    stored = {"i0.png": [("approved", 2), ("approved", 1)], "i1.png": [("approved", 2)]}
    assert logged == [stored]  # the log was written, in the transaction that was then undone
    assert _saves(repo) == before

    assert client.post(f"/projects/{project}/annotations/batch", json=body).status_code == 200
    assert _saves(repo) == stored  # a proposal changes no annotation


def test_a_bulk_accept_logs_the_batches_it_stored(
    client: TestClient, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(project)
    guess = {**BUS, "attributes": {"line": "7"}}
    body = {"predictions": {"i1.png": [guess, guess], "i2.png": [guess]}}
    assert client.post(f"/projects/{project}/annotations/batch", json=body).status_code == 200
    before = _saves(repo)
    accept, last = proposals.accept, repo.images.ids_named(["i2.png"])["i2.png"]

    def failing(where: ProjectRepository, wanted: annotation_scope.AnnotationScope) -> dict[str, object]:
        done = accept(where, wanted)
        if wanted.image_ids == [last]:
            raise RuntimeError("the disk is full")
        return done

    def run() -> None:
        request = BulkRequest.model_validate({"action": "accept_predictions", "images": ["i1.png", "i2.png"]})
        with connection() as conn:
            user_id = conn.execute(select(users.c.id)).scalars().first()
        bulk.run_bulk(repo, request, user_id=user_id, handle=JobHandle(Job(id="j", kind="bulk", key="k")))

    monkeypatch.setattr(bulk, "CHUNK", 1)
    with monkeypatch.context() as patched, pytest.raises(RuntimeError):
        patched.setattr(proposals, "accept", failing)
        run()
    assert _saves(repo) == before | {"i1.png": [("accepted", 2)]}
    run()
    assert _saves(repo) == before | {"i1.png": [("accepted", 2)], "i2.png": [("accepted", 1)]}


def test_a_merge_logs_each_image_once_and_nothing_when_undone(
    project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(project)
    committing.commit(repo, "labels")
    branches.create_branch(repo, "fix")
    image_id = repo.images.ids_named(["i0.png"])["i0.png"]
    branches.write_branch(repo, "fix", image_id, repo.annotations.of_image(image_id, predictions=False)[:1])
    committing.commit(repo, "one car", branch="fix")
    assert (before := _saves(repo)) == {
        "i0.png": [("approved", 2)]
    }  # a commit and a branch change no annotation
    logged: list[dict[str, list[tuple[str, int]]]] = []

    def failing(*args: object, **kwargs: object) -> None:
        logged.append(_saves(repo))
        raise RuntimeError("the disk is full")

    merged = {"i0.png": [("approved", 2), ("merged", 1)]}
    with monkeypatch.context() as patched, pytest.raises(RuntimeError):
        patched.setattr("visiofirm.db.refs.Refs.advance", failing)
        merging.merge(repo, "fix")
    assert logged == [merged] and _saves(repo) == before
    assert len(repo.annotations.of_image(image_id, predictions=False)) == 2
    merging.merge(repo, "fix")
    assert _saves(repo) == merged
