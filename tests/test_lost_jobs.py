"""What becomes of a job when the process that runs it says nothing for long, or ends."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping

import pytest
import queueing
from pydantic import JsonValue

from visiofirm.db.schema import migrate
from visiofirm.errors import Conflict
from visiofirm.observability.incidents.reading import get_incident
from visiofirm.services.jobs import JobHandle, JobResult, JobState, task
from visiofirm.services.queue import CLAIMED_KEY, QUEUE_KEY, QueueJobs

queue = queueing.queue


@pytest.fixture(autouse=True)
def tables() -> None:
    migrate()


class Clock:
    """Redis's, moved on by hand."""

    def __init__(self) -> None:
        self.now = time.time()

    def __call__(self, _by: object = None) -> float:
        return self.now


@pytest.fixture
def clock(queue: QueueJobs, monkeypatch: pytest.MonkeyPatch) -> Clock:
    moved = Clock()
    monkeypatch.setattr(queue.claims, "now", moved)
    return moved


@pytest.fixture
def second(queue: QueueJobs, clock: Clock, monkeypatch: pytest.MonkeyPatch) -> Iterator[QueueJobs]:
    """Another process at the same queue."""
    other = QueueJobs(queueing.REDIS_URL, beat_seconds=queueing.NEVER)
    monkeypatch.setattr(other.claims, "now", clock)
    yield other
    other.shutdown()


def _kind(work: Callable[[JobHandle], JobResult]) -> str:
    """A kind of job that is done by this."""
    kind = f"unit-{uuid.uuid4().hex[:8]}"

    @task(kind)
    def _run(handle: JobHandle, _payload: Mapping[str, JsonValue]) -> JobResult:
        return work(handle)

    return kind


def _is_lost(queue: QueueJobs, job_id: str) -> None:
    found = queue.get(job_id)
    assert (found.state, found.error_code) == (JobState.FAILED, "job_lost")
    assert found.detail is not None and "ended" in found.detail and found.finished_at is not None
    assert found.incident is not None and get_incident(found.incident).source == "job"
    assert queue._redis.llen(CLAIMED_KEY) == 0


def test_a_job_that_says_nothing_for_hours_is_started_once(
    queue: QueueJobs, second: QueueJobs, clock: Clock
) -> None:
    """The process that it runs in says that it is alive, whatever the work does."""
    taken_up, started = [], clock.now

    def silent(_handle: JobHandle) -> JobResult:
        for _ in range(120):
            clock.now += queue.claims.every
            queue.claims.beat()
            taken_up.append(second.requeue_stale())
        assert second.get(job.id).state is JobState.RUNNING
        return {"done": True}

    job = queue.submit(_kind(silent), "lost:hours", payload={})
    claimed = queue.claim(timeout=5)
    assert claimed is not None
    queue.execute(claimed)
    assert sum(taken_up) == 0 and clock.now - started > 5 * queue.claims.lost_after
    assert second.get(job.id).result == {"done": True}
    assert (queue._redis.llen(QUEUE_KEY), queue._redis.llen(CLAIMED_KEY)) == (0, 0)


def test_a_process_says_so_by_itself(queue: QueueJobs) -> None:
    often = QueueJobs(queueing.REDIS_URL, beat_seconds=0.01)
    said: set[str | None] = set()

    def silent(handle: JobHandle) -> JobResult:
        give_up = time.monotonic() + 30
        while len(said) < 3 and time.monotonic() < give_up:
            said.add(queue._redis.hget(f"visiofirm:job:{handle.job.id}", "alive_at"))
        return None

    try:
        often.submit(_kind(silent), "lost:beats", payload={})
        claimed = often.claim(timeout=5)
        assert claimed is not None
        often.execute(claimed)
        assert len(said) == 3
    finally:
        often.shutdown()


def test_by_default_a_job_is_lost_after_five_minutes_of_silence(queue: QueueJobs) -> None:
    usual = QueueJobs(queueing.REDIS_URL)
    usual.shutdown()
    assert (usual.claims.every, usual.claims.lost_after) == (15, 300)


def test_a_job_whose_worker_ended_is_taken_up(queue: QueueJobs, second: QueueJobs, clock: Clock) -> None:
    job = queue.submit("unit-queue", "lost:worker", payload={})
    assert queue.claim(timeout=5) is not None
    clock.now += second.claims.lost_after - 1
    assert second.requeue_stale() == 0
    clock.now += 2
    assert second.requeue_stale() == 1
    assert second.get(job.id).state is JobState.PENDING
    again = second.claim(timeout=5)
    assert again is not None and again.id == job.id


def test_a_process_that_goes_on_takes_up_what_another_left(queue: QueueJobs) -> None:
    """No worker has to start for it."""
    job = queue.submit("unit-queue", "lost:sweep", payload={})
    assert queue.claim(timeout=5) is not None
    queue._redis.hset(f"visiofirm:job:{job.id}", "alive_at", "1")
    looking = QueueJobs(queueing.REDIS_URL, beat_seconds=0.01)
    try:
        assert looking.claim(timeout=20) is not None
    finally:
        looking.shutdown()


def test_a_run_that_was_given_up_stops_and_says_nothing_more(
    queue: QueueJobs, second: QueueJobs, clock: Clock
) -> None:
    """Its machine slept, say: the job is another's by now."""

    went_on = threading.Event()

    def asleep(handle: JobHandle) -> JobResult:
        clock.now += second.claims.lost_after + 1
        assert second.requeue_stale() == 1
        assert second.claim(timeout=5) is not None
        handle.progress(70, "from the one that slept")
        handle.raise_if_cancelled()
        went_on.set()
        return None

    job = queue.submit(_kind(asleep), "lost:asleep", payload={})
    claimed = queue.claim(timeout=5)
    assert claimed is not None
    queue.execute(claimed)
    assert not went_on.is_set()
    found = second.get(job.id)
    assert (found.state, found.detail) == (JobState.PENDING, None)
    assert queue._redis.lrange(CLAIMED_KEY, 0, -1) == [job.id]


def test_a_job_that_ends_each_worker_is_marked_as_failed(
    queue: QueueJobs, second: QueueJobs, clock: Clock
) -> None:
    job = queue.submit("unit-queue", "lost:always", payload={})
    for _run in range(3):
        assert queue.claim(timeout=5) is not None
        clock.now += second.claims.lost_after + 1
        second.requeue_stale()
    _is_lost(second, job.id)
    assert queue._redis.llen(QUEUE_KEY) == 0
    assert queue.submit("unit-queue", "lost:always", payload={}).id != job.id


def test_a_job_that_only_its_own_process_can_run_is_marked_as_failed(
    queue: QueueJobs, second: QueueJobs, clock: Clock
) -> None:
    began, ended = threading.Event(), threading.Event()

    def work(_handle: JobHandle) -> JobResult:
        began.set()
        ended.wait(60)
        return None

    job = queue.submit("unit-local", "lost:local", work)
    try:
        assert began.wait(30)
        assert second.requeue_stale() == 0
        clock.now += second.claims.lost_after + 1
        assert second.requeue_stale() == 0
        _is_lost(second, job.id)
    finally:
        ended.set()
        for thread in threading.enumerate():
            if thread.name == f"visiofirm-local-{job.id}":
                thread.join()
    _is_lost(second, job.id)  # what the lost run says at its end is not heard


def test_a_job_that_waited_long_for_its_worker_is_not_started_twice(
    queue: QueueJobs, second: QueueJobs, clock: Clock
) -> None:
    """Another process looks just after a worker took it, and just before that worker said so."""
    queue.submit("unit-queue", "lost:waited", payload={})
    clock.now += 100 * second.claims.lost_after
    queue._redis.lmove(QUEUE_KEY, CLAIMED_KEY, "RIGHT", "LEFT")
    assert second.requeue_stale() == 0
    clock.now += 6 * second.claims.lost_after + 1  # and that worker ended there
    assert second.requeue_stale() == 1
    clock.now += 100 * second.claims.lost_after
    assert queue.claim(timeout=5) is not None
    assert second.requeue_stale() == 0


def test_two_that_look_at_once_take_a_job_up_once(queue: QueueJobs, second: QueueJobs, clock: Clock) -> None:
    for number in range(20):
        queue.submit("unit-queue", f"lost:both:{number}", payload={})
        assert queue.claim(timeout=5) is not None
    clock.now += second.claims.lost_after + 1
    looks = [threading.Thread(target=one.requeue_stale) for one in (queue, second, queue, second)]
    for look in looks:
        look.start()
    for look in looks:
        look.join()
    waiting = queue._redis.lrange(QUEUE_KEY, 0, -1)
    assert len(waiting) == len(set(waiting)) == 20


def test_of_two_that_ask_for_the_same_at_once_one_is_refused(queue: QueueJobs, second: QueueJobs) -> None:
    for number in range(20):
        together, made = threading.Barrier(2), []

        def ask(jobs: QueueJobs, key: str, together=together, made=made) -> None:
            together.wait()
            try:
                made.append(jobs.submit("unit-queue", key, payload={}))
            except Conflict:
                pass

        asking = [threading.Thread(target=ask, args=(jobs, f"both:{number}")) for jobs in (queue, second)]
        for one in asking:
            one.start()
        for one in asking:
            one.join()
        assert len(made) == 1
