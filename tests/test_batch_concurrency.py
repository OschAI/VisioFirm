"""The batch write beside other writers: locks, agent sessions, giving way, and what fails after it."""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress

import batch_fixtures
import pytest
from batch_fixtures import BUS, CAR, _png, _repo
from fastapi.testclient import TestClient
from sqlalchemy import insert, select

from visiofirm.core.actor import Actor, acting_as
from visiofirm.db import annotations
from visiofirm.db.engine import after_commit, atomic, connection, get_engine, lock_rows, transaction
from visiofirm.db.tables import agent_message, agent_session, image, users
from visiofirm.domain import Annotation, AnnotationKind, BBox
from visiofirm.errors import Conflict, DatabaseBusy
from visiofirm.schemas import AnnotationBatch
from visiofirm.services import semantic
from visiofirm.services.annotating import saving, undoing
from visiofirm.services.annotating.batch import save_batch

client = batch_fixtures.client
project = batch_fixtures.project


def test_two_batches_sharing_images_in_opposite_order_are_both_stored(
    client: TestClient, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each writes its first image, then waits for the other to have done so: they must not hold each other up."""
    write = annotations.Annotations.replace
    begun = threading.Barrier(2, timeout=1.5)
    waited = threading.local()

    def meeting(self: annotations.Annotations, *args: object, **kwargs: object) -> int:
        saved = write(self, *args, **kwargs)  # type: ignore[arg-type]
        if not getattr(waited, "once", False):
            waited.once = True
            with suppress(threading.BrokenBarrierError):  # the other is waiting for this one to finish
                begun.wait()
        return saved

    monkeypatch.setattr(annotations.Annotations, "replace", meeting)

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
                saving.save_annotations(_repo(project), image_id, [car])

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(write, [found.image_id for found in repo.images.all()]))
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
        rows = [repo.annotations.rows(found.image_id) for found in repo.images.all()]
        return [[{k: v for k, v in row.items() if k not in anew} for row in of_one] for of_one in rows]

    before = stored()
    body = AnnotationBatch.model_validate(
        {
            "annotations": {"i0.png": [], "i1.png": [CAR]},
            "predictions": {"i1.png": [BUS | {"attributes": {"line": "7"}}]},
        }
    )
    with acting_as(Actor(user_id=user_id, kind="agent", session_id=session_id)):
        save_batch(repo, body)
        with connection() as conn:
            roles = select(agent_message.c.role).where(agent_message.c.session_id == session_id)
            kept = list(conn.execute(roles.order_by(agent_message.c.seq)).scalars())
        assert kept == ["journal"] * 2 + ["journal_after"] * 2
        assert len(undoing.undo_session(repo, session_id)["restored"]) == 2
    assert stored() == before


def test_having_to_give_way_to_another_writer_is_not_a_server_error(client: TestClient, project: str) -> None:
    """PostgreSQL ends one side of a deadlock: a conflict. SQLite gives up after a wait: the database is busy."""
    first, second, _ = (found.image_id for found in _repo(project).images.all())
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
