"""Who runs which job of the queue, and which jobs nobody runs any more.

A process that runs a job says every few seconds that it is alive, whatever the
job itself does. One that has said nothing for long has ended, and its job is
taken up or given up by :meth:`visiofirm.services.queue.QueueJobs.requeue_stale`.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING

from visiofirm.services.jobs import Job

if TYPE_CHECKING:
    from redis import Redis
    from redis.client import Pipeline

logger = logging.getLogger(__name__)

CLAIMED_KEY = "visiofirm:claimed"
# A job is lost after this many times that its process should have said that it is alive.
MISSED_BEATS = 20
# And one that names no holder after this many times as long: a worker of an earlier version never says anything.
UNNAMED = 6


def job_key(job_id: str) -> str:
    return f"visiofirm:job:{job_id}"


def text(answered: str | bytes) -> str:
    return answered if isinstance(answered, str) else answered.decode()


def read(redis: Redis, name: str) -> dict[str, str]:
    """A job's record; empty when there is none."""
    return {text(part): text(value) for part, value in redis.hgetall(name).items()}


def put(pipe: Pipeline, job_id: str, record: Mapping[str, str]) -> None:
    pipe.hset(job_key(job_id), items=[text for pair in record.items() for text in pair])


class Claims:
    """The jobs that this process holds, and a look at those of the others."""

    def __init__(self, redis: Redis, *, brief: Redis, every: float) -> None:
        """``brief`` is a connection that gives up soon, for a question that is asked again."""
        self.every = every
        self.lost_after = MISSED_BEATS * every
        self.me = uuid.uuid4().hex
        self._redis = redis
        self._brief = brief
        self._running: dict[str, Job] = {}
        self._held_at: dict[str, tuple[float, float]] = {}

    def now(self, by: Redis | None = None) -> float:
        """By the clock of Redis: those of two machines differ."""
        seconds, micros = (by or self._redis).time()
        return float(seconds) + float(micros) / 1e6

    def marks(self, by: Redis | None = None) -> dict[str, str]:
        """What says on a job's record that this process holds it, and is alive."""
        return {"holder": self.me, "alive_at": str(self.now(by))}

    # ------------------------------------------------------------------- mine
    def take(self, job_id: str) -> bool:
        """Hold a claimed job, which begins a run of it; not one that is another's by now."""

        def begin(pipe: Pipeline) -> None:
            put(pipe, job_id, self.marks())
            pipe.hincrby(job_key(job_id), "runs", 1)

        return self._change(job_id, lambda holder, _alive_at: holder is None, begin)

    def write(self, job: Job, change: Callable[[Pipeline], None], *, by: Redis | None = None) -> bool:
        """Change the record of a job that this process holds; where it lost the job, the run is told to stop."""

        def alive(pipe: Pipeline) -> None:
            put(pipe, job.id, self.marks(by))
            change(pipe)

        held = self._change(job.id, lambda holder, _alive_at: holder == self.me, alive, by=by)
        if not held:
            job.stop()
        return held

    @contextmanager
    def running(self, job: Job) -> Iterator[None]:
        """Say that this process is alive for as long as it runs the job."""
        self._running[job.id] = job
        try:
            yield
        finally:
            del self._running[job.id]
            self._held_at.pop(job.id, None)

    def renew(self, job: Job) -> bool:
        """Say that this process is alive; whether the job is still its own."""
        return self._hold(job, self._redis)

    def renew_at_once(self, job: Job) -> bool:
        """The same for one that asks again: without an answer soon, an error."""
        return self._hold(job, self._brief)

    def _hold(self, job: Job, by: Redis) -> bool:
        asked_at = _both_clocks()
        held = self.write(job, _nothing_else, by=by)
        if held and job.id in self._running:
            self._held_at[job.id] = asked_at
        else:
            self._held_at.pop(job.id, None)
        return held

    def left(self, job: Job) -> float:
        """Seconds before another process may take the job, by what this one last heard; nobody is asked."""
        if job.id not in self._held_at:
            return 0.0
        passed = (now - then for now, then in zip(_both_clocks(), self._held_at[job.id], strict=True))
        return self.lost_after - max(passed)

    def beat(self) -> None:
        for job in list(self._running.values()):
            if not self.renew(job):
                logger.warning(
                    "Job %s (%s) was given to another process: this one was silent", job.id, job.kind
                )

    # ----------------------------------------------------------------- others'
    def silent_since(self, job_id: str, record: Mapping[str, str]) -> str | None:
        """When a claimed job was last heard of, if that is too long ago for its process to be alive."""
        alive_at = record.get("alive_at")
        if alive_at is None:  # taken from the queue a moment ago, by one that has not said so yet
            self._redis.hsetnx(job_key(job_id), "alive_at", str(self.now()))
            return None
        allowed = self.lost_after if "holder" in record else UNNAMED * self.lost_after
        return alive_at if self.now() - float(alive_at) > allowed else None

    def take_from(self, job_id: str, silent_since: str, change: Callable[[Pipeline], None]) -> bool:
        """Change the record of a job that was lost, unless it has been heard of or another process was faster."""
        return self._change(job_id, lambda _holder, alive_at: alive_at == silent_since, change)

    def _change(
        self,
        job_id: str,
        allowed: Callable[[str | None, str | None], bool],
        change: Callable[[Pipeline], None],
        *,
        by: Redis | None = None,
    ) -> bool:
        """In one step: nothing else changes the record between the question and the change."""

        def attempt(pipe: Pipeline) -> None:
            said = pipe.hmget(job_key(job_id), ["holder", "alive_at"])
            holder, alive_at = (None if mark is None else text(mark) for mark in said)
            if allowed(holder, alive_at):
                pipe.multi()
                change(pipe)

        return bool(
            (by or self._redis).transaction(attempt, job_key(job_id))
        )  # nothing done, nothing answered


def _both_clocks() -> tuple[float, float]:
    """One goes on while the computer sleeps, the other is never set back."""
    return time.time(), time.monotonic()


def _nothing_else(_pipe: Pipeline) -> None:
    """The marks alone."""


class Keeper:
    """A thread that does something every few seconds until it is stopped."""

    def __init__(self, look: Callable[[], object], *, every: float) -> None:
        self._look = look
        self._every = every
        self._stopping = threading.Event()
        threading.Thread(target=self._run, name="visiofirm-jobs", daemon=True).start()

    def _run(self) -> None:
        while not self._stopping.wait(self._every):
            self._look()

    def stop(self) -> None:
        self._stopping.set()
