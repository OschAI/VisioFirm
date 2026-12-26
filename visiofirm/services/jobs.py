"""Background jobs: what one is, and the contract of what runs them.

Two backends share it, so that the deployment shape is a setting:

* ``InProcessJobs`` in :mod:`visiofirm.services.local_jobs` -- a thread pool in the web
  process. The default, and the whole of the local single-user story.
* ``QueueJobs`` in :mod:`visiofirm.services.queue` -- Redis-backed, so the
  platform enqueues and separate ``visiofirm worker`` processes execute.

Work reaches a backend two ways.  ``work`` is a callable and is all the
in-process backend needs.  A queue cannot ship a closure between processes, so
distributable jobs additionally carry a ``payload``: a JSON-serialisable dict
that a :func:`task`-registered handler reconstructs the closure from on the
worker side.  A job submitted without one still runs -- it simply runs wherever
it was submitted.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from time import time
from typing import Literal

from pydantic import JsonValue

from visiofirm.core.actor import current as current_actor
from visiofirm.errors import NotFound
from visiofirm.observability.context import current_request_id
from visiofirm.schemas.base import JobCounts, JobStatus
from visiofirm.services.worker_roster import Abilities

JobResult = Mapping[str, JsonValue] | None
# What someone has to be allowed on the project for a job of theirs to start.
Right = Literal["write", "review", "media", "export", "settings"]
JobWork = Callable[["JobHandle"], JobResult]


class JobState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_final(self) -> bool:
        return self in (JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED)


@dataclass(slots=True)
class Job:
    id: str
    kind: str
    key: str
    state: JobState = JobState.PENDING
    progress: float = 0.0
    detail: str | None = None
    result: JobResult = None
    created_at: float = field(default_factory=time)
    started_at: float | None = None
    finished_at: float | None = None
    # Who submitted it: only they may poll or cancel it. None outside a request.
    owner_id: int | None = field(default_factory=lambda: current_actor().user_id)
    # The access token it was sent with, if any: revoked, it starts nothing more.
    token_id: int | None = field(default_factory=lambda: current_actor().token_id)
    # The project it works on, by folder. A token limited to some projects sees
    # only their jobs, and none of those that name no project.
    project: str | None = None
    # What its owner still has to be allowed on that project when it starts; None for the project's own upkeep.
    right: Right | None = "write"
    # The request that started it: its logs and its incident carry the same id.
    request_id: str | None = field(default_factory=current_request_id)
    # What the work counts in, when it counts: 30 of 48 "images".
    done: int | None = None
    total: int | None = None
    items: str | None = None
    # Set when it failed: the error's code (``cuda_oom`` offers the CPU), and
    # the incident an unexpected failure was filed under.
    error_code: str | None = None
    incident: str | None = None
    _cancel: threading.Event = field(default_factory=threading.Event)

    def stop(self) -> None:
        """Ask the run of it to stop at its next checkpoint."""
        self._cancel.set()

    @property
    def stopping(self) -> bool:
        return self._cancel.is_set()

    def visible_to(self, user_id: int) -> bool:
        """Whether this account submitted it, and the token it came with reaches its project."""
        reach = current_actor().projects
        return self.owner_id == user_id and (reach is None or self.project in reach)

    @property
    def eta_s(self) -> float | None:
        """Seconds left at the pace so far; None until there is a pace to go by."""
        if self.state is not JobState.RUNNING or self.started_at is None or not 0 < self.progress < 100:
            return None
        elapsed = time() - self.started_at
        return round(elapsed * (100 - self.progress) / self.progress, 1)

    def status(self) -> JobStatus:
        """What is told of it."""
        counts = None
        if self.total is not None:
            counts = JobCounts(done=self.done or 0, total=self.total, items=self.items)
        return JobStatus(
            id=self.id,
            kind=self.kind,
            target=self.key,
            state=self.state.value,
            progress=round(self.progress, 2),
            detail=self.detail,
            result=None if self.result is None else dict(self.result),
            request_id=self.request_id,
            started_at=self.started_at,
            eta_s=self.eta_s,
            counts=counts,
            error_code=self.error_code,
            incident=self.incident,
        )

    def snapshot(self) -> dict[str, JsonValue]:
        return self.status().model_dump(mode="json")


class JobCancelled(BaseException):
    """Raised inside a worker when the job has been asked to stop, or was given to another process.

    No ``Exception``, as in asyncio: work that goes on when one image fails must not go on after this.
    """


@dataclass(slots=True)
class JobHandle:
    """What a worker is given: report progress, and notice cancellation.

    ``sync`` and ``is_cancelled`` are what let the same handle serve both
    backends.  In-process they are unset and the handle just mutates the job;
    a queue worker supplies them so progress reaches Redis and a cancel
    requested on another machine is seen here.
    """

    job: Job
    sync: Callable[[Job], None] | None = None
    is_cancelled: Callable[[], bool] | None = None

    def progress(
        self,
        percent: float,
        detail: str | None = None,
        *,
        done: int | None = None,
        total: int | None = None,
        items: str | None = None,
    ) -> None:
        """Report how far along the work is; ``done`` of ``total`` ``items`` when it counts."""
        self.job.progress = max(0.0, min(100.0, float(percent)))
        if detail is not None:
            self.job.detail = detail
        if total is not None:
            self.job.done, self.job.total, self.job.items = done, total, items
        if self.sync is not None:
            self.sync(self.job)

    @property
    def cancelled(self) -> bool:
        if self.is_cancelled is not None and self.is_cancelled():
            return True
        return self.job.stopping

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise JobCancelled(self.job.id)


# --------------------------------------------------------------- task registry

TaskHandler = Callable[["JobHandle", Mapping[str, JsonValue]], JobResult]
_TASKS: dict[str, TaskHandler] = {}


def task(kind: str) -> Callable[[TaskHandler], TaskHandler]:
    """Register the handler a worker uses to rebuild a job of this ``kind``.

    The handler receives the job's payload and must reconstruct whatever the
    submitting closure had captured -- a repository, a request model -- from
    plain data, because nothing else survives the trip to another process.
    """

    def decorate(handler: TaskHandler) -> TaskHandler:
        _TASKS[kind] = handler
        return handler

    return decorate


def registered_tasks() -> list[str]:
    return sorted(_TASKS)


def run_task(kind: str, payload: Mapping[str, JsonValue], handle: JobHandle) -> JobResult:
    """Execute a registered task. Raises :class:`NotFound` for unknown kinds."""
    handler = _TASKS.get(kind)
    if handler is None:
        raise NotFound("No task registered for this job kind", kind=kind, known=registered_tasks())
    return handler(handle, payload)


# ------------------------------------------------------------------- contract


class JobBackend(ABC):
    """Where background work is tracked and executed."""

    unavailable: tuple[type[Exception], ...] = ()
    """What it raises, besides this package's own errors, when it cannot be reached."""

    @abstractmethod
    def submit(
        self,
        kind: str,
        key: str,
        work: JobWork | None = None,
        *,
        payload: Mapping[str, JsonValue] | None = None,
        project: str | None = None,
        right: Right | None = "write",
    ) -> Job:
        """Start a job. ``key`` identifies the target, one live job per key.

        ``project`` is the folder of the project it works on, and ``right`` what the caller must still be allowed
        there when the job starts, which may be much later. It is None for upkeep that has to be done whoever
        caused it.
        """

    @abstractmethod
    def get(self, job_id: str) -> Job:
        """Look a job up by id, raising :class:`NotFound` when absent."""

    @abstractmethod
    def find(self, key: str) -> Job | None:
        """The most recent job for a target key, if any."""

    @abstractmethod
    def active(self) -> list[Job]:
        """Jobs that have not reached a final state."""

    def workers(self, kind: str) -> list[Abilities] | None:
        """What each worker that may take a job of this kind can run; None where this process runs the jobs."""
        return None

    def own(self, job_id: str, user_id: int) -> Job:
        """The job, if the caller submitted it and may see its project; any other does not exist."""
        job = self.get(job_id)
        if not job.visible_to(user_id):
            raise NotFound("Job not found", job_id=job_id)
        return job

    def active_for(self, user_id: int) -> list[Job]:
        """The caller's jobs that have not reached a final state."""
        return [job for job in self.active() if job.visible_to(user_id)]

    @abstractmethod
    def cancel(self, job_id: str) -> bool:
        """Ask a job to stop. False when it had already finished."""

    @abstractmethod
    def shutdown(self) -> None:
        """Release resources. Safe to call twice."""
