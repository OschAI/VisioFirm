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
from visiofirm.errors import Conflict, NotFound, VisioFirmError
from visiofirm.observability.context import bind_request_id, current_request_id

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
    started_at: float | None = None
    finished_at: float | None = None
    # Who submitted it: only they may poll or cancel it. None outside a request.
    owner_id: int | None = field(default_factory=lambda: current_actor().user_id)
    # The project it works on, by folder. A token limited to some projects sees
    # only their jobs, and none of those that name no project.
    project: str | None = None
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

    def snapshot(self) -> dict[str, Any]:
        counts = (
            None if self.total is None else {"done": self.done or 0, "total": self.total, "items": self.items}
        )
        return {
            "id": self.id,
            "kind": self.kind,
            "target": self.key,
            "state": str(self.state),
            "progress": round(self.progress, 2),
            "detail": self.detail,
            "result": self.result,
            "request_id": self.request_id,
            "started_at": self.started_at,
            "eta_s": self.eta_s,
            "counts": counts,
            "error_code": self.error_code,
            "incident": self.incident,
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
        project: str | None = None,
    ) -> Job:
        """Start a job. ``key`` identifies the target, one live job per key.

        ``project`` is the folder of the project it works on.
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


JOB_FAILED = "The job stopped on an unexpected error. The administrator can see it under Incidents."


def _file_incident(job: Job, exc: Exception) -> str:
    from visiofirm.observability.incidents import Where, record_exception

    where = Where(
        request_id=job.request_id,
        user_id=job.owner_id,
        context={"job_id": job.id, "kind": job.kind},
    )
    return record_exception("job", exc, culprit=f"job {job.kind}", where=where)


def out_of_gpu_memory(exc: BaseException) -> bool:
    """torch's ``torch.cuda.OutOfMemoryError``, recognised without importing torch."""
    return type(exc).__name__ == "OutOfMemoryError"


def _execute(job: Job, work: JobWork, handle: JobHandle) -> None:
    """Run work against a job, recording the outcome on it either way.

    A deliberate refusal keeps its client-safe message. Anything else is filed
    as an incident and the job says only that, never the raw exception text.
    """
    bind_request_id(job.request_id)
    job.state = JobState.RUNNING
    job.started_at = time()
    try:
        job.result = work(handle)
        job.state = JobState.CANCELLED if handle.cancelled else JobState.COMPLETED
        if job.state is JobState.COMPLETED:
            job.progress = 100.0
    except JobCancelled:
        job.state = JobState.CANCELLED
        job.detail = "Cancelled"
    # The state goes last: whoever polls a failed job finds its incident on it.
    except VisioFirmError as exc:
        job.detail, job.error_code = exc.detail, exc.code
        if exc.status_code >= 500:
            logger.error("job %s (%s) failed: %s", job.id, job.kind, exc.detail)
            job.incident = _file_incident(job, exc)
        else:
            logger.warning("job %s (%s) refused: %s", job.id, job.kind, exc.detail)
        job.state = JobState.FAILED
    except Exception as exc:  # noqa: BLE001 - filed as an incident, logged with traceback
        if out_of_gpu_memory(exc):
            # Not a bug: the run can go on on the CPU, which the error code offers.
            logger.warning("job %s (%s) ran out of GPU memory", job.id, job.kind)
            job.detail, job.error_code = "The GPU ran out of memory.", "cuda_oom"
        else:
            logger.exception("job %s (%s) failed", job.id, job.kind)
            job.detail, job.error_code = JOB_FAILED, "internal_error"
            job.incident = _file_incident(job, exc)
        job.state = JobState.FAILED
    finally:
        job.finished_at = time()
        bind_request_id(None)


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
        project: str | None = None,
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

            job = Job(id=uuid.uuid4().hex[:12], kind=kind, key=key, project=project)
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
