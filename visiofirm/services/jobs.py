"""Background jobs: the backend contract and its in-process implementation.

Replaces seven module-level dicts -- ``preannotation_status``,
``preannotation_progress``, ``blind_trust_status``, ``blind_trust_progress``,
``tracking_status``, ``tracking_progress`` and ``tracking_results`` -- which
grew without bound, were mutated from worker threads without a lock, and were
keyed by project name so two runs of anything silently clobbered each other.
It also drops the watcher thread: the old ``run_threaded`` started a *second*
thread per job purely to poll progress once a second.

Two backends share one contract so the deployment shape is a setting, not a
rewrite:

* :class:`InProcessJobs` -- a thread pool in the web process. The default, and
  the whole of the local single-user story.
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

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - import-time typing only
    from visiofirm.config import Settings
import threading
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import StrEnum
from time import time
from typing import Any

from visiofirm.actor import current as current_actor
from visiofirm.errors import Conflict, NotFound

logger = logging.getLogger(__name__)

JobWork = Callable[["JobHandle"], Any]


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
    result: Any = None
    created_at: float = field(default_factory=time)
    finished_at: float | None = None
    # Who submitted it: only they may poll or cancel it. None outside a request.
    owner_id: int | None = field(default_factory=lambda: current_actor().user_id)
    _cancel: threading.Event = field(default_factory=threading.Event)

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "state": str(self.state),
            "progress": round(self.progress, 2),
            "detail": self.detail,
            "result": self.result,
        }


class JobCancelled(RuntimeError):
    """Raised inside a worker when the job has been asked to stop."""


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

    def progress(self, percent: float, detail: str | None = None) -> None:
        self.job.progress = max(0.0, min(100.0, float(percent)))
        if detail is not None:
            self.job.detail = detail
        if self.sync is not None:
            self.sync(self.job)

    @property
    def cancelled(self) -> bool:
        if self.is_cancelled is not None and self.is_cancelled():
            return True
        return self.job._cancel.is_set()

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise JobCancelled(self.job.id)


# --------------------------------------------------------------- task registry

TaskHandler = Callable[["JobHandle", Mapping[str, Any]], Any]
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


def get_task(kind: str) -> TaskHandler | None:
    return _TASKS.get(kind)


def registered_tasks() -> list[str]:
    return sorted(_TASKS)


def run_task(kind: str, payload: Mapping[str, Any], handle: JobHandle) -> Any:
    """Execute a registered task. Raises :class:`NotFound` for unknown kinds."""
    handler = _TASKS.get(kind)
    if handler is None:
        raise NotFound("No task registered for this job kind", kind=kind, known=registered_tasks())
    return handler(handle, payload)


# ------------------------------------------------------------------- contract


class JobBackend(ABC):
    """Where background work is tracked and executed."""

    @abstractmethod
    def submit(
        self,
        kind: str,
        key: str,
        work: JobWork | None = None,
        *,
        payload: Mapping[str, Any] | None = None,
    ) -> Job:
        """Start a job. ``key`` identifies the target, one live job per key."""

    @abstractmethod
    def get(self, job_id: str) -> Job:
        """Look a job up by id, raising :class:`NotFound` when absent."""

    @abstractmethod
    def find(self, key: str) -> Job | None:
        """The most recent job for a target key, if any."""

    @abstractmethod
    def active(self) -> list[Job]:
        """Jobs that have not reached a final state."""

    @abstractmethod
    def cancel(self, job_id: str) -> bool:
        """Ask a job to stop. False when it had already finished."""

    @abstractmethod
    def shutdown(self) -> None:
        """Release resources. Safe to call twice."""


def _execute(job: Job, work: JobWork, handle: JobHandle) -> None:
    """Run work against a job, recording the outcome on it either way."""
    job.state = JobState.RUNNING
    try:
        job.result = work(handle)
        job.state = JobState.CANCELLED if handle.cancelled else JobState.COMPLETED
        if job.state is JobState.COMPLETED:
            job.progress = 100.0
    except JobCancelled:
        job.state = JobState.CANCELLED
        job.detail = "Cancelled"
    except Exception as exc:  # noqa: BLE001 - recorded on the job, logged with traceback
        job.state = JobState.FAILED
        job.detail = str(exc)
        logger.exception("job %s (%s) failed", job.id, job.kind)
    finally:
        job.finished_at = time()


class InProcessJobs(JobBackend):
    """Thread-safe, bounded registry running jobs in the web process."""

    def __init__(self, *, max_workers: int = 2, history: int = 100) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="visiofirm-job")
        self._jobs: dict[str, Job] = {}
        self._by_key: dict[str, str] = {}
        self._lock = threading.Lock()
        self._history = history

    def submit(
        self,
        kind: str,
        key: str,
        work: JobWork | None = None,
        *,
        payload: Mapping[str, Any] | None = None,
    ) -> Job:
        if work is None:
            if payload is None:
                raise NotFound("A job needs either work or a payload", kind=kind, key=key)
            captured = dict(payload)

            def work(handle: JobHandle) -> Any:  # noqa: F811 - deliberate rebind
                return run_task(kind, captured, handle)

        with self._lock:
            existing_id = self._by_key.get(key)
            existing = self._jobs.get(existing_id) if existing_id else None
            if existing is not None and not existing.state.is_final:
                raise Conflict("A job is already running for this target", key=key, job_id=existing.id)

            job = Job(id=uuid.uuid4().hex[:12], kind=kind, key=key)
            self._jobs[job.id] = job
            self._by_key[key] = job.id
            self._evict_locked()

        self._pool.submit(_execute, job, work, JobHandle(job))
        return job

    def get(self, job_id: str) -> Job:
        job = self._jobs.get(job_id)
        if job is None:
            raise NotFound("Job not found", job_id=job_id)
        return job

    def find(self, key: str) -> Job | None:
        with self._lock:
            job_id = self._by_key.get(key)
        return self._jobs.get(job_id) if job_id else None

    def active(self) -> list[Job]:
        return [j for j in list(self._jobs.values()) if not j.state.is_final]

    def cancel(self, job_id: str) -> bool:
        job = self.get(job_id)
        if job.state.is_final:
            return False
        job._cancel.set()
        return True

    def _evict_locked(self) -> None:
        finished = sorted(
            (j for j in self._jobs.values() if j.state.is_final and j.finished_at),
            key=lambda j: j.finished_at or 0.0,
        )
        for job in finished[: max(0, len(finished) - self._history)]:
            self._jobs.pop(job.id, None)
            if self._by_key.get(job.key) == job.id:
                self._by_key.pop(job.key, None)

    def shutdown(self) -> None:
        for job in self.active():
            job._cancel.set()
        self._pool.shutdown(wait=False, cancel_futures=True)


# ``JobRegistry`` was the only name before the backends were split out.
JobRegistry = InProcessJobs


def create_job_backend(settings: Settings | None = None) -> JobBackend:
    """Build the backend named by configuration.

    Falls back to in-process with a warning rather than refusing to start: a
    platform that cannot reach Redis should still serve annotation work.
    """
    from visiofirm.config import get_settings

    settings = settings or get_settings()
    if settings.job_backend == "redis":
        try:
            from visiofirm.services.queue import QueueJobs

            backend = QueueJobs(settings.redis_url, history_seconds=settings.job_history_seconds)
            logger.info("Job backend: redis at %s", settings.redis_url)
            return backend
        except Exception as exc:  # noqa: BLE001 - degraded, not fatal
            logger.error(
                "Redis job backend unavailable (%s); falling back to in-process. "
                "Install with: pip install 'visiofirm[queue]'",
                exc,
            )
    return InProcessJobs(max_workers=settings.job_workers, history=settings.job_history)
