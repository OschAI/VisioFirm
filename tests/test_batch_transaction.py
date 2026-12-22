"""The batch write is one transaction: a failure anywhere leaves every image as it was."""

from __future__ import annotations

import io
import threading
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import suppress
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from httpx import Response
from PIL import Image
from sqlalchemy import insert, select

from visiofirm import events
from visiofirm.actor import Actor, acting_as
from visiofirm.api.v1.batch import save_batch
from visiofirm.config import get_settings
from visiofirm.db.engine import after_commit, atomic, connection, get_engine, lock_rows, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import agent_message, agent_session, annotation_save, image, users
from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.errors import Conflict, DatabaseBusy
from visiofirm.schemas import AnnotationBatch, BulkRequest
from visiofirm.services import annotating, bulk, columns, semantic, versioning
from visiofirm.services.jobs import Job, JobHandle

CAR = {"label": "car", "bbox": [1, 1, 5, 5]}
BUS = {"label": "bus", "bbox": [2, 2, 6, 6], "confidence": 0.5}


def _png(seed: int) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.full((40, 50, 3), seed * 40, np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    import visiofirm
    from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db

    init_db()
    name = f"batch{uuid.uuid4().hex[:6]}"
    create_user("Batch", "Writer", name, f"{name}@test.local", "pw-long-enough", "acme")
    key = generate_api_key(get_user_by_username(name).id)
    with TestClient(visiofirm.create_app(), raise_server_exceptions=False) as found:
        found.headers["Authorization"] = f"Bearer {key}"
        found.base_url = f"{found.base_url}/api/v1"
        yield found


@pytest.fixture
def project(client: TestClient) -> str:
    """Three images; i0 has a saved car, and a bus must say its line number."""
    body = {"name": f"Batch{uuid.uuid4().hex[:6]}", "setup_type": "Bounding Box", "classes": ["car", "bus"]}
    name = client.post("/projects", json=body).json()["name"]
    files = [("files", (f"i{i}.png", _png(i), "image/png")) for i in range(3)]
    assert client.post(f"/projects/{name}/images", files=files).status_code == 201
    line = {"key": "line", "type": "text", "required": True}
    schema = client.put(f"/projects/{name}/classes/bus/schema", json={"attributes": [line]})
    assert schema.status_code == 200, schema.text
    saved = client.put(
        f"/projects/{name}/images/i0.png/annotations",
        json={"annotations": [CAR, CAR | {"bbox": [9, 9, 4, 4]}]},
    )
    assert saved.status_code == 200, saved.text
    return name


def _repo(project: str) -> ProjectRepository:
    return ProjectRepository.open(get_settings().projects_dir / project)


@pytest.fixture
def heard() -> Iterator[list[str]]:
    actions: list[str] = []

    def listen(event: events.Event) -> None:
        actions.append(event.action)

    events.subscribe("*", listen)
    yield actions
    events.unsubscribe(listen)


def _state(client: TestClient, project: str) -> list[object]:
    """Everything a batch may change: rows with their ids, review state, stages and runs."""
    pages = [client.get(f"/projects/{project}/images/i{i}.png/annotations").json() for i in range(3)]
    images = client.get(f"/projects/{project}/images/page").json()["items"]
    return [pages, images, client.get(f"/projects/{project}/runs").json()]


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
    add = ProjectRepository.add_predictions
    written: list[int] = []

    def failing(self: ProjectRepository, image_id: int, *args: object, **kwargs: object) -> int:
        if written:
            raise RuntimeError("the disk is full")
        written.append(image_id)
        return add(self, image_id, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(ProjectRepository, "add_predictions", failing)
    body = {"annotations": {"i0.png": [CAR]}, "predictions": {"i1.png": [BUS], "i2.png": [BUS]}}
    assert client.post(f"/projects/{project}/annotations/batch", json=body).status_code == 500
    assert written and _state(client, project) == before and heard == []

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
    versioning.commit(repo, "labels")
    versioning.create_branch(repo, "fix")
    image_id = repo.image_ids_named(["i1.png"])["i1.png"]
    versioning.write_branch(repo, "fix", image_id, repo.annotations(image_id, predictions=False)[:1])
    versioning.commit(repo, "one car", branch="fix")
    merged = versioning.merge(repo, "fix")
    assert merged["images_applied"] == 1 and cars() == [1, 1, 1]
    assert versioning.uncommitted(repo) == 0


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
    read = columns._load_snapshot
    batch = {"annotations": {"i0.png": [CAR], "i1.png": [CAR, CAR | {"bbox": [9, 9, 4, 4]}], "i2.png": [CAR]}}
    saves: list[Future[Response]] = []

    with ThreadPoolExecutor(1) as other:

        def read_then_save(*args: Any) -> object:
            found = read(*args)
            if not saves:
                saves.append(other.submit(client.post, f"/projects/{project}/annotations/batch", json=batch))
                wait(saves, timeout=1.5)  # it gets through, or waits for the recompute
            return found

        monkeypatch.setattr(columns, "_load_snapshot", read_then_save)
        columns.recompute_all(_repo(project), keys=["cars"])
        saved = saves[0].result(timeout=30)
    assert saved.status_code == 200, saved.text
    assert cars() == [1, 2, 1]


def _saves(repo: ProjectRepository) -> dict[str, list[tuple[str, int]]]:
    """Each image's save log, oldest first: what was done, and how many objects it left."""
    log = select(image.c.path, annotation_save.c.action, annotation_save.c.objects)
    log = log.join(image, image.c.id == annotation_save.c.image_id).order_by(annotation_save.c.id)
    found: dict[str, list[tuple[str, int]]] = {}
    with connection() as conn:
        for path, action, objects in conn.execute(log.where(image.c.project_id == repo.project_id)):
            found.setdefault(versioning.image_key(path), []).append((action, objects))
    return found


def test_a_batch_logs_each_image_once_and_nothing_when_undone(
    client: TestClient, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(project)
    before = _saves(repo)
    assert before == {"i0.png": [("approved", 2)]}
    logged: list[dict[str, list[tuple[str, int]]]] = []

    def failing(self: ProjectRepository, *args: object, **kwargs: object) -> int:
        logged.append(_saves(self))
        raise RuntimeError("the disk is full")

    body = {
        "annotations": {"i0.png": [CAR], "i1.png": [CAR, CAR | {"bbox": [9, 9, 4, 4]}]},
        "predictions": {"i1.png": [BUS], "i2.png": [BUS]},
    }
    with monkeypatch.context() as patched:
        patched.setattr(ProjectRepository, "add_predictions", failing)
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
    accept, last = annotating.accept, repo.image_ids_named(["i2.png"])["i2.png"]

    def failing(where: ProjectRepository, **scope: object) -> dict[str, object]:
        done = accept(where, **scope)
        if scope["image_ids"] == [last]:
            raise RuntimeError("the disk is full")
        return done

    def run() -> None:
        request = BulkRequest.model_validate({"action": "accept_predictions", "images": ["i1.png", "i2.png"]})
        with connection() as conn:
            user_id = conn.execute(select(users.c.id)).scalars().first()
        bulk.run_bulk(repo, request, user_id=user_id, handle=JobHandle(Job(id="j", kind="bulk", key="k")))

    monkeypatch.setattr(bulk, "CHUNK", 1)
    with monkeypatch.context() as patched:
        patched.setattr(annotating, "accept", failing)
        with pytest.raises(RuntimeError):
            run()
    assert _saves(repo) == before | {"i1.png": [("accepted", 2)]}
    run()
    assert _saves(repo) == before | {"i1.png": [("accepted", 2)], "i2.png": [("accepted", 1)]}


def test_a_merge_logs_each_image_once_and_nothing_when_undone(
    project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(project)
    versioning.commit(repo, "labels")
    versioning.create_branch(repo, "fix")
    image_id = repo.image_ids_named(["i0.png"])["i0.png"]
    versioning.write_branch(repo, "fix", image_id, repo.annotations(image_id, predictions=False)[:1])
    versioning.commit(repo, "one car", branch="fix")
    before = _saves(repo)
    assert before == {"i0.png": [("approved", 2)]}  # a commit and a branch change no annotation
    logged: list[dict[str, list[tuple[str, int]]]] = []

    def failing(*args: object, **kwargs: object) -> None:
        logged.append(_saves(repo))
        raise RuntimeError("the disk is full")

    merged = {"i0.png": [("approved", 2), ("merged", 1)]}
    with monkeypatch.context() as patched:
        patched.setattr(versioning, "_set_ref", failing)
        with pytest.raises(RuntimeError):
            versioning.merge(repo, "fix")
    assert logged == [merged] and _saves(repo) == before
    assert len(repo.annotations(image_id, predictions=False)) == 2

    versioning.merge(repo, "fix")
    assert _saves(repo) == merged


def test_two_batches_sharing_images_in_opposite_order_are_both_stored(
    client: TestClient, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each writes its first image, then waits for the other to have done so: they must not hold each other up."""
    write = ProjectRepository.replace_annotations
    begun = threading.Barrier(2, timeout=1.5)
    waited = threading.local()

    def meeting(self: ProjectRepository, *args: object, **kwargs: object) -> int:
        saved = write(self, *args, **kwargs)  # type: ignore[arg-type]
        if not getattr(waited, "once", False):
            waited.once = True
            with suppress(threading.BrokenBarrierError):  # the other is waiting for this one to finish
                begun.wait()
        return saved

    monkeypatch.setattr(ProjectRepository, "replace_annotations", meeting)

    def save(names: tuple[str, ...]) -> int:
        body = {"annotations": {name: [CAR] for name in names}}
        return client.post(f"/projects/{project}/annotations/batch", json=body).status_code

    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(save, [("i0.png", "i1.png"), ("i1.png", "i0.png")]))
    assert answers == [200, 200]


def test_a_batch_holds_up_no_other_save_while_it_works_on_pixels(
    client: TestClient, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Settling label maps is the slow part of a large batch; SQLite has one writer at a time."""
    body = {"name": f"Maps{uuid.uuid4().hex[:6]}", "setup_type": "Semantic Segmentation", "classes": ["road"]}
    maps = client.post("/projects", json=body).json()["name"]
    files = [("files", (f"m{i}.png", _png(i), "image/png")) for i in range(2)]
    assert client.post(f"/projects/{maps}/images", files=files).status_code == 201
    settle = semantic.disjoint
    meanwhile: list[int] = []

    def settling(*args: object) -> list[Annotation]:
        def save() -> int:
            url = f"/projects/{project}/images/i0.png/annotations"
            return client.put(url, json={"annotations": [CAR]}).status_code

        with ThreadPoolExecutor(1) as pool:
            meanwhile.append(pool.submit(save).result(timeout=30))
        return settle(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(semantic, "disjoint", settling)
    road = {"label": "road", "mask": {"size": [40, 50], "counts": [0, 2000]}}
    for kind in ("annotations", "predictions"):
        saved = client.post(
            f"/projects/{maps}/annotations/batch", json={kind: {"m0.png": [road], "m1.png": [road]}}
        )
        assert saved.status_code == 200, saved.text
    assert meanwhile == [200] * 4


def test_writers_in_one_agent_session_number_their_journal_entries_once(
    client: TestClient, project: str
) -> None:
    session_id = uuid.uuid4().hex
    with transaction() as conn:
        user_id = conn.execute(select(users.c.id)).scalars().first()
        conn.execute(insert(agent_session).values(id=session_id, user_id=user_id, channel="mcp"))
    repo = _repo(project)
    car = Annotation(label="car", kind=AnnotationKind.RECT, box=BBox(1, 1, 5, 5))

    def write(image_id: int) -> None:
        with acting_as(Actor(user_id=user_id, kind="agent", session_id=session_id)):
            for _ in range(10):
                annotating.save_annotations(_repo(project), image_id, [car])

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(write, [found.image_id for found in repo.images()]))
    with connection() as conn:
        numbers = conn.execute(
            select(agent_message.c.seq).where(agent_message.c.session_id == session_id).order_by("seq")
        ).scalars()
        assert list(numbers) == list(range(1, 34))  # three images as they were, and as each save left them


def test_an_agents_batch_is_undone_as_one(client: TestClient, project: str) -> None:
    """Each image is on record once, as it was before the batch, annotations and predictions alike."""
    session_id = uuid.uuid4().hex
    with transaction() as conn:
        user_id = conn.execute(select(users.c.id)).scalars().first()
        conn.execute(insert(agent_session).values(id=session_id, user_id=user_id, channel="mcp"))
    repo = _repo(project)

    def stored() -> list[list[dict[str, object]]]:
        """Each image's rows but for what a restored one gets anew."""
        anew = ("id", "created_at", "updated_at")
        rows = [repo.image_rows(found.image_id) for found in repo.images()]
        return [[{k: v for k, v in row.items() if k not in anew} for row in of_one] for of_one in rows]

    before = stored()
    body = AnnotationBatch.model_validate(
        {
            "annotations": {"i0.png": [], "i1.png": [CAR]},
            "predictions": {"i1.png": [BUS | {"attributes": {"line": "7"}}]},
        }
    )
    with acting_as(Actor(user_id=user_id, kind="agent", session_id=session_id)):
        save_batch(project, body, None, repo)  # type: ignore[arg-type]
        with connection() as conn:
            roles = select(agent_message.c.role).where(agent_message.c.session_id == session_id)
            kept = list(conn.execute(roles.order_by(agent_message.c.seq)).scalars())
        assert kept == ["journal"] * 2 + ["journal_after"] * 2
        assert len(annotating.undo_session(repo, session_id)["restored"]) == 2
    assert stored() == before


def test_having_to_give_way_to_another_writer_is_not_a_server_error(client: TestClient, project: str) -> None:
    """PostgreSQL ends one side of a deadlock: a conflict. SQLite gives up after a wait: the database is busy."""
    first, second, _ = (found.image_id for found in _repo(project).images())
    if get_engine().dialect.name == "sqlite":
        with atomic(), get_engine().connect() as other:
            other.exec_driver_sql("PRAGMA busy_timeout = 20")
            try:
                with pytest.raises(DatabaseBusy, match="Try again"):
                    other.exec_driver_sql("BEGIN IMMEDIATE")
            finally:
                other.invalidate()  # its short wait is this test's alone
        return
    ready = threading.Barrier(2, timeout=10)

    def take(order: tuple[int, int]) -> str:
        try:
            with transaction() as conn:
                lock_rows(conn, image.c.id, order[:1])
                ready.wait()
                lock_rows(conn, image.c.id, order[1:])
        except Conflict:
            return "conflict"
        return "stored"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(take, [(first, second), (second, first)])) == ["conflict", "stored"]


def test_one_failing_action_after_a_commit_stops_neither_the_rest_nor_the_caller(client: TestClient) -> None:
    ran: list[str] = []

    def fail() -> None:
        raise RuntimeError("the receiver is down")

    with atomic():
        after_commit(fail)
        after_commit(lambda: ran.append("next"))
    assert ran == ["next"]


def test_a_value_the_database_cannot_hold_is_refused(client: TestClient) -> None:
    body = {
        "name": f"Scan{uuid.uuid4().hex[:6]}",
        "setup_type": "Text Recognition (OCR)",
        "classes": ["word"],
    }
    name = client.post("/projects", json=body).json()["name"]
    files = [("files", ("page.png", _png(1), "image/png"))]
    assert client.post(f"/projects/{name}/images", files=files).status_code == 201
    url = f"/projects/{name}/images/page.png/annotations"
    word = {"label": "word", "bbox": [1, 1, 5, 5]}

    def texts() -> list[str | None]:
        return [found["text"] for found in client.get(url).json()["annotations"]]

    text = "a\x00b"
    saved = client.put(url, json={"annotations": [word | {"text": text}]})

    if get_engine().dialect.name == "sqlite":
        assert saved.status_code == 200 and texts() == [text]
        return
    assert saved.status_code == 400, saved.text
    assert saved.json()["error"] == "invalid_request" and text not in saved.json()["detail"]
    assert texts() == [], "nothing of the refused save may stay"
    assert client.put(url, json={"annotations": [word | {"text": "ab"}]}).status_code == 200
    assert texts() == ["ab"]
