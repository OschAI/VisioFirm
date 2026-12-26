"""A run whose job was given to another process stores nothing more; what earlier versions left is seen to."""

from __future__ import annotations

import json
import socket
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import suppress
from urllib.parse import urlsplit

import pytest
import queueing
from sqlalchemy import event
from sqlalchemy.exc import DBAPIError
from test_lost_jobs import Clock, _is_lost, _kind, clock, second, tables

from visiofirm.db import settings
from visiofirm.db.engine import atomic, get_engine, only_while_held, transaction
from visiofirm.db.tables import platform_setting
from visiofirm.errors import Conflict
from visiofirm.services.jobs import JobCancelled, JobHandle, JobResult, JobState
from visiofirm.services.queue import CLAIMED_KEY, QUEUE_KEY, QueueJobs, queue_key

queue = queueing.queue
__all__ = ["clock", "second", "tables"]  # fixtures

LONG = 30 * 60  # seconds that a worker of an earlier version may be silent


def _at_once(key: str) -> None:
    settings.install_put(key, "stored")


def _together(key: str) -> None:
    with atomic():
        settings.install_put(key, "stored")


def _by_hand(key: str) -> None:
    with transaction() as conn:
        conn.execute(platform_setting.insert().values(scope="install", scope_id=0, key=key, value='"stored"'))


@pytest.mark.parametrize("store", [_at_once, _together, _by_hand])
@pytest.mark.parametrize("payload", [{}, None])
def test_what_it_would_store_is_taken_back(
    queue: QueueJobs,
    second: QueueJobs,
    clock: Clock,
    store: Callable[[str], None],
    payload: dict[str, object] | None,
) -> None:
    """Whatever kind of job it is, and one that catches the errors of each image too."""
    before, after, stopped = (f"unit.{uuid.uuid4().hex}" for _ in range(3))
    went_on: list[bool] = []

    def asleep(handle: JobHandle) -> JobResult:
        store(before)
        clock.now += second.claims.lost_after + 1
        elsewhere = threading.Thread(target=second.requeue_stale)
        elsewhere.start()
        elsewhere.join()
        try:
            store(after)
        except Exception:  # an image that fails does not end a run
            went_on.append(True)
        handle.raise_if_cancelled()
        store(stopped)
        return None

    if payload is None:
        job = queue.submit("unit-local", f"away:{before}", asleep)
        queueing.wait_for_local(job.id)
    else:
        job = queue.submit(_kind(asleep), f"away:{before}", payload=payload)
        claimed = queue.claim(timeout=5)
        assert claimed is not None
        queue.execute(claimed)
    assert [settings.install_get(key) for key in (before, after, stopped)] == ["stored", None, None]
    assert went_on == []
    expected = JobState.FAILED if payload is None else JobState.PENDING
    assert second.get(job.id).state is expected


def test_a_run_that_still_has_its_job_stores_and_is_alive(
    queue: QueueJobs, second: QueueJobs, clock: Clock
) -> None:
    """To store is to be alive: nobody takes the job up while what was allowed is written."""
    key = f"unit.{uuid.uuid4().hex}"

    def slow(_handle: JobHandle) -> JobResult:
        for _ in range(3):
            clock.now += second.claims.lost_after - 1
            settings.install_put(key, "stored")
            assert second.requeue_stale() == 0
        return {"done": True}

    job = queue.submit(_kind(slow), "away:alive", payload={})
    claimed = queue.claim(timeout=5)
    assert claimed is not None
    assert queue.execute(claimed).state is JobState.COMPLETED
    assert settings.install_get(key) == "stored" and second.get(job.id).result == {"done": True}


def test_outside_a_job_nothing_is_asked(queue: QueueJobs) -> None:
    key = f"unit.{uuid.uuid4().hex}"
    queue.submit("unit-queue", "away:outside", payload={})
    settings.install_put(key, "stored")
    assert settings.install_get(key) == "stored"


def _of_1_6_1(queue: QueueJobs, key: str, *, state: str = "running", payload: bool = False) -> str:
    """A job as 1.6.1 and the betas kept it: nothing says who runs it."""
    job_id = uuid.uuid4().hex[:12]
    record = {"id": job_id, "kind": "unit-old", "key": key, "state": state, "progress": "10.0", "detail": ""}
    record |= {"result": "null", "created_at": str(time.time()), "finished_at": "", "owner_id": ""}
    if payload:
        record |= {"payload": json.dumps({}), "pool": "default"}
    queue._redis.hset(f"visiofirm:job:{job_id}", mapping=record)
    queue._redis.set(f"visiofirm:target:{key}", job_id)
    return job_id


def _started_now(clock: Clock, monkeypatch: pytest.MonkeyPatch) -> QueueJobs:
    fresh = QueueJobs(queueing.REDIS_URL, beat_seconds=queueing.NEVER)
    fresh.claims.every, fresh.claims.lost_after = 15.0, 300.0
    monkeypatch.setattr(fresh.claims, "now", clock)
    return fresh


def test_a_job_that_an_earlier_platform_ran_itself_does_not_block_its_target(
    queue: QueueJobs, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    left = _of_1_6_1(queue, "track:p:1")
    fresh = _started_now(clock, monkeypatch)
    try:
        fresh.requeue_stale()
        with pytest.raises(Conflict):
            fresh.submit("track", "track:p:1", payload={})
        clock.now += LONG + 1
        fresh.requeue_stale()
        _is_lost(fresh, left)
        assert fresh.submit("track", "track:p:1", payload={}).id != left
    finally:
        fresh.shutdown()


def test_a_job_with_a_payload_that_is_in_no_list_is_started_again(
    queue: QueueJobs, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    left = _of_1_6_1(queue, "old:lost", payload=True)
    fresh = _started_now(clock, monkeypatch)
    try:
        fresh.requeue_stale()
        clock.now += LONG + 1
        assert fresh.requeue_stale() == 1
        claimed = fresh.claim(timeout=5)
        assert claimed is not None and claimed.id == left
    finally:
        fresh.shutdown()


def test_at_the_start_only_what_is_in_no_list_is_looked_for(
    queue: QueueJobs, second: QueueJobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    from visiofirm.plugins import registry

    waiting = queue.submit("unit-queue", "start:waiting", payload={})
    monkeypatch.setattr(registry, "job_router", lambda _kind, _payload: ("gpu", 0))
    pooled = queue.submit("unit-queue", "start:pooled", payload={})
    done = _of_1_6_1(queue, "start:done", state="completed")
    running = queue.submit("unit-queue", "start:running", payload={})
    assert queue.claim(timeout=5, pool="gpu") is not None  # the pooled one: it waited longest
    left = _of_1_6_1(queue, "start:left")
    for _ in range(2):
        QueueJobs(queueing.REDIS_URL, beat_seconds=queueing.NEVER).shutdown()
    assert queue._redis.lrange(QUEUE_KEY, 0, -1) == [waiting.id]
    assert queue._redis.lrange(queue_key("gpu"), 0, -1) == [running.id]
    assert sorted(queue._redis.lrange(CLAIMED_KEY, 0, -1)) == sorted([pooled.id, left])
    assert queue.get(done).state is JobState.COMPLETED


def test_a_worker_of_an_earlier_version_has_thirty_minutes(
    queue: QueueJobs, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It never says that it is alive."""
    old = _of_1_6_1(queue, "old:worker", payload=True)
    queue._redis.lpush(CLAIMED_KEY, old)
    fresh = _started_now(clock, monkeypatch)
    try:
        assert fresh.requeue_stale() == 0
        clock.now += LONG - 1
        assert fresh.requeue_stale() == 0
        clock.now += 2
        assert fresh.requeue_stale() == 1
    finally:
        fresh.shutdown()


def test_the_run_is_ended_by_what_no_except_of_an_image_catches() -> None:
    assert not issubclass(JobCancelled, Exception)


def test_a_commit_that_comes_too_late_is_refused_by_the_server() -> None:
    """Asleep between the last look and the commit; SQLite has nobody that could tell."""
    engine = get_engine()
    if engine.dialect.name == "sqlite":
        pytest.skip("the time of a transaction is limited by PostgreSQL")
    key = f"unit.{uuid.uuid4().hex}"

    def asleep(_conn: object) -> None:
        time.sleep(1)

    event.listen(engine, "commit", asleep)
    try:
        with pytest.raises(DBAPIError), only_while_held(lambda: None, left=lambda: 0.1):
            settings.install_put(key, "stored")
    finally:
        event.remove(engine, "commit", asleep)
    assert settings.install_get(key) is None


def test_a_transaction_that_outlasts_the_right_stores_nothing(
    queue: QueueJobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The right was given before it began, and nothing was heard of it since: a computer that slept."""
    key = f"unit.{uuid.uuid4().hex}"
    real = time.time

    def work(_handle: JobHandle) -> JobResult:
        with transaction() as conn:
            conn.execute(
                platform_setting.insert().values(scope="install", scope_id=0, key=key, value='"stored"')
            )
            monkeypatch.setattr(time, "time", lambda: real() + queue.claims.lost_after + 1)
        return None

    job = queue.submit("unit-local", key, work)
    queueing.wait_for_local(job.id)
    assert settings.install_get(key) is None


def test_others_save_while_redis_is_slow(wire: Wire, through: QueueJobs) -> None:
    """One question has several answers. It is asked before anything is locked."""
    answers_after = 2.8
    keys = [f"unit.{uuid.uuid4().hex}" for _ in range(2)]
    waited: list[float] = []

    def another() -> None:
        until = time.monotonic() + 4 * answers_after
        while time.monotonic() < until:
            before = time.monotonic()
            try:
                settings.install_put(keys[1], "stored")
            finally:
                waited.append(time.monotonic() - before)

    def work(_handle: JobHandle) -> JobResult:
        wire.slow = answers_after
        beside = threading.Thread(target=another)
        beside.start()
        _by_hand(keys[0])
        beside.join()
        wire.slow = 0.0
        return None

    queueing.wait_for_local(through.submit("unit-local", keys[0], work).id)
    assert max(waited) < 1
    assert [settings.install_get(key) for key in keys] == ["stored", "stored"]


class Wire:
    """Passes on what is said between this process and Redis, until it is cut or hangs."""

    def __init__(self, server: str) -> None:
        place = urlsplit(server)
        self._server = (place.hostname or "localhost", place.port or 6379)
        self._open = threading.Event()
        self._open.set()
        self.slow = 0.0  # seconds before each answer
        self._listening = socket.create_server(("127.0.0.1", 0))
        self._ends: list[socket.socket] = []
        self.url = f"redis://127.0.0.1:{self._listening.getsockname()[1]}{place.path}"
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                here, _address = self._listening.accept()
            except OSError:
                return
            there = socket.create_connection(self._server)
            self._ends += [here, there]
            for one, other, answers in ((here, there, False), (there, here, True)):
                threading.Thread(target=self._pass_on, args=(one, other, answers), daemon=True).start()

    def _pass_on(self, one: socket.socket, other: socket.socket, answers: bool) -> None:
        try:
            while said := one.recv(65536):
                self._open.wait()
                time.sleep(self.slow if answers else 0)
                other.sendall(said)
            other.close()
        except OSError:
            one.close()
            other.close()

    def hang(self) -> None:
        self._open.clear()

    def go_on(self) -> None:
        self._open.set()

    def cut(self) -> None:
        """Every connection ends, as one that a firewall found idle; new ones are taken."""
        for end in self._ends:
            with suppress(OSError):
                end.shutdown(socket.SHUT_RDWR)

    def close(self) -> None:
        self._open.set()
        self._listening.close()
        self.cut()


@pytest.fixture
def wire(queue: QueueJobs) -> Iterator[Wire]:
    made = Wire(queueing.REDIS_URL)
    yield made
    made.close()


@pytest.fixture
def through(wire: Wire) -> Iterator[QueueJobs]:
    backend = QueueJobs(wire.url, history_seconds=60, beat_seconds=queueing.NEVER)
    yield backend
    backend.shutdown()


def test_a_redis_that_is_silent_for_a_while_costs_nothing(wire: Wire, through: QueueJobs) -> None:
    """Longer than one answer is waited for: it is asked again."""
    key = f"unit.{uuid.uuid4().hex}"

    def work(_handle: JobHandle) -> JobResult:
        wire.hang()
        threading.Timer(5, wire.go_on).start()
        _by_hand(key)
        return None

    job = through.submit("unit-local", key, work)
    queueing.wait_for_local(job.id)
    assert settings.install_get(key) == "stored" and through.get(job.id).state is JobState.COMPLETED


def test_a_redis_that_stays_silent_ends_the_run_and_skips_nothing(
    wire: Wire, through: QueueJobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not one image after the other: nothing more could be stored."""
    monkeypatch.setattr("visiofirm.services.queue.ASKS_FOR", 1.0)
    keys = [f"unit.{uuid.uuid4().hex}" for _ in range(2)]
    skipped: list[str] = []

    def work(_handle: JobHandle) -> JobResult:
        wire.hang()
        for key in keys:
            try:
                _by_hand(key)
            except Exception:  # an image that fails does not end a run
                skipped.append(key)
            finally:
                wire.go_on()
        return None

    job = through.submit("unit-local", keys[0], work)
    queueing.wait_for_local(job.id)
    found = through.get(job.id)
    assert skipped == [] and [settings.install_get(key) for key in keys] == [None, None]
    assert found.state is JobState.FAILED and found.detail is not None and "did not answer" in found.detail
    assert found.error_code == "queue_unavailable"


def test_a_connection_that_ended_meanwhile_ends_no_run(wire: Wire, through: QueueJobs) -> None:
    keys = [f"unit.{uuid.uuid4().hex}" for _ in range(2)]

    def work(_handle: JobHandle) -> JobResult:
        _by_hand(keys[0])
        wire.cut()
        _by_hand(keys[1])
        return None

    job = through.submit("unit-local", keys[0], work)
    queueing.wait_for_local(job.id)
    assert [settings.install_get(key) for key in keys] == ["stored", "stored"]
    assert through.get(job.id).state is JobState.COMPLETED
