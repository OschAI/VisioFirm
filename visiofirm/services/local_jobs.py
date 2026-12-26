"""Jobs run by threads of this process."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from functools import partial

from pydantic import JsonValue

from visiofirm.errors import Conflict, NotFound
from visiofirm.services.job_running import execute
from visiofirm.services.jobs import Job, JobBackend, JobHandle, JobWork, Right, run_task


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
        payload: Mapping[str, JsonValue] | None = None,
        project: str | None = None,
        right: Right | None = "write",
    ) -> Job:
        if work is None:
            if payload is None:
                raise NotFound("A job needs either work or a payload", kind=kind, key=key)
            work = partial(run_task, kind, dict(payload))
        with self._lock:
            existing_id = self._by_key.get(key)
            existing = self._jobs.get(existing_id) if existing_id else None
            if existing is not None and not existing.state.is_final:
                raise Conflict("A job is already running for this target", key=key, job_id=existing.id)

            job = Job(id=uuid.uuid4().hex[:12], kind=kind, key=key, project=project, right=right)
            self._jobs[job.id] = job
            self._by_key[key] = job.id
            self._evict_locked()

        self._pool.submit(execute, job, work, JobHandle(job))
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
        job.stop()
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
            job.stop()
        self._pool.shutdown(wait=False, cancel_futures=True)
