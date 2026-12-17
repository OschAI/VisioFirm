"""Redis-backed job queue, and the worker loop that drains it.

The platform process enqueues; one or more ``visiofirm worker`` processes
claim and execute.  That is what lets the model stack live on a GPU box while
the API stays a ~120 MB container, and what lets pre-annotation survive a
platform restart.

Reliability comes from a claim list rather than a plain pop: a job moves from
``queue`` to ``claimed`` atomically, so a worker dying mid-job leaves evidence
instead of silently dropping the work.  :meth:`QueueJobs.requeue_stale` puts
such jobs back.

``redis`` is an optional dependency (``pip install 'visiofirm[queue]'``); the
import lives in the constructor so importing this module never costs anything.
"""

from __future__ import annotations

import json
import logging
import signal
import threading
import time
import uuid
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from visiofirm.errors import Conflict, NotFound, VisioFirmError
from visiofirm.services.jobs import (
    Job,
    JobBackend,
    JobHandle,
    JobState,
    JobWork,
    registered_tasks,
    run_task,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from redis import Redis

logger = logging.getLogger(__name__)

PREFIX = "visiofirm"
QUEUE_KEY = f"{PREFIX}:queue"
CLAIMED_KEY = f"{PREFIX}:claimed"


def queue_key(pool: str = "default") -> str:
    return QUEUE_KEY if pool in ("", "default") else f"{QUEUE_KEY}:{pool}"


def route(kind: str, payload: Mapping[str, Any] | None) -> tuple[str, int]:
    """The pool and priority for a job: a plugin's router decides (GPU pools,
    per-org priorities); without one there is one pool and one priority."""
    from visiofirm.plugins import registry

    if registry.job_router is None:
        return "default", 0
    try:
        pool, priority = registry.job_router(kind, dict(payload or {}))
    except Exception:  # noqa: BLE001 - a broken router must not lose the job
        logger.exception("Job router failed for %s; using the default pool", kind)
        return "default", 0
    return pool or "default", int(priority or 0)


def _job_key(job_id: str) -> str:
    return f"{PREFIX}:job:{job_id}"


def _target_key(key: str) -> str:
    return f"{PREFIX}:target:{key}"


class QueueUnavailable(VisioFirmError):
    """Redis was named as the job backend but cannot be reached."""

    status_code = 503
    code = "queue_unavailable"


class QueueJobs(JobBackend):
    """Jobs tracked in Redis and executed by separate worker processes."""

    def __init__(
        self,
        url: str = "redis://localhost:6379/0",
        *,
        history_seconds: int = 3600,
        claim_timeout: int = 1800,
    ) -> None:
        try:
            from redis import Redis
            from redis.exceptions import RedisError
        except ImportError as exc:
            raise QueueUnavailable(
                "The redis job backend needs the 'queue' extra",
                hint="pip install 'visiofirm[queue]'",
            ) from exc

        self._errors = RedisError
        self._redis: Redis = Redis.from_url(url, decode_responses=True)
        try:
            self._redis.ping()
        except RedisError as exc:
            raise QueueUnavailable("Cannot reach Redis", url=url, cause=str(exc)) from exc

        self.url = url
        self.history_seconds = history_seconds
        self.claim_timeout = claim_timeout

    # ------------------------------------------------------------ serialising
    @staticmethod
    def _dump(job: Job, payload: Mapping[str, Any] | None = None) -> dict[str, str]:
        record = {
            "id": job.id,
            "kind": job.kind,
            "key": job.key,
            "state": str(job.state),
            "progress": str(job.progress),
            "detail": job.detail or "",
            "result": json.dumps(job.result),
            "created_at": str(job.created_at),
            "started_at": "" if job.started_at is None else str(job.started_at),
            "finished_at": "" if job.finished_at is None else str(job.finished_at),
            "owner_id": "" if job.owner_id is None else str(job.owner_id),
            "project": job.project or "",
            "request_id": job.request_id or "",
            "done": "" if job.done is None else str(job.done),
            "total": "" if job.total is None else str(job.total),
            "items": job.items or "",
            "error_code": job.error_code or "",
            "incident": job.incident or "",
        }
        if payload is not None:
            record["payload"] = json.dumps(dict(payload))
        return record

    @staticmethod
    def _load(record: Mapping[str, str]) -> Job:
        job = Job(
            id=record["id"],
            kind=record["kind"],
            key=record["key"],
            state=JobState(record["state"]),
            progress=float(record.get("progress") or 0.0),
            detail=record.get("detail") or None,
            created_at=float(record.get("created_at") or 0.0),
            owner_id=int(record["owner_id"]) if record.get("owner_id") else None,
            project=record.get("project") or None,
            request_id=record.get("request_id") or None,
            done=int(record["done"]) if record.get("done") else None,
            total=int(record["total"]) if record.get("total") else None,
            items=record.get("items") or None,
            error_code=record.get("error_code") or None,
            incident=record.get("incident") or None,
        )
        try:
            job.result = json.loads(record.get("result") or "null")
        except json.JSONDecodeError:
            job.result = None
        started = record.get("started_at") or ""
        job.started_at = float(started) if started else None
        finished = record.get("finished_at") or ""
        job.finished_at = float(finished) if finished else None
        return job

    def _write(self, job: Job, payload: Mapping[str, Any] | None = None) -> None:
        name = _job_key(job.id)
        pipe = self._redis.pipeline()
        pipe.hset(name, mapping=self._dump(job, payload))
        if job.state.is_final:
            # Finished jobs expire instead of accumulating; the in-process
            # backend bounds the same growth by evicting oldest-first.
            pipe.expire(name, self.history_seconds)
            pipe.expire(_target_key(job.key), self.history_seconds)
        pipe.execute()

    def _read(self, job_id: str) -> dict[str, str] | None:
        record = self._redis.hgetall(_job_key(job_id))
        return record or None

    # ---------------------------------------------------------------- backend
    def submit(
        self,
        kind: str,
        key: str,
        work: JobWork | None = None,
        *,
        payload: Mapping[str, Any] | None = None,
        project: str | None = None,
    ) -> Job:
        """Enqueue a job for a worker to claim.

        A job with no payload cannot cross a process boundary, so it runs here
        instead -- correct, but not distributed.  Submit with ``payload=`` and
        a registered task to get it off this process.
        """
        existing = self.find(key)
        if existing is not None and not existing.state.is_final:
            raise Conflict("A job is already running for this target", key=key, job_id=existing.id)

        job = Job(id=uuid.uuid4().hex[:12], kind=kind, key=key, project=project)

        if payload is None:
            # No payload means nothing a worker could rebuild the job from, so
            # it runs here.  Correct, just not distributed.
            logger.warning(
                "Job %s (%s) has no payload; running it in this process. "
                "Submit with payload= to hand it to a worker.",
                job.id,
                kind,
            )
            return self._run_locally(job, work, payload)

        # Deliberately not checked against the local task registry: requiring
        # the handler here would make the platform import the model stack it
        # was split apart to avoid.  A worker without the handler fails the job
        # with a typed error naming the kind, which is the right place to learn
        # about a version skew.

        pool, priority = route(kind, payload)
        self._write(job, payload)
        pipe = self._redis.pipeline()
        pipe.hset(_job_key(job.id), "pool", pool)
        pipe.set(_target_key(key), job.id)
        # Workers take from the right: urgent work jumps the line.
        (pipe.rpush if priority > 0 else pipe.lpush)(queue_key(pool), job.id)
        pipe.execute()
        logger.info("Queued job %s (%s) for %s on pool %s", job.id, kind, key, pool)
        return job

    def _run_locally(self, job: Job, work: JobWork | None, payload: Mapping[str, Any] | None) -> Job:
        """Execute an undistributable job on the submitting process."""
        from visiofirm.services.jobs import _execute

        if work is None and payload is None:
            raise NotFound("A job needs either work or a payload", kind=job.kind, key=job.key)
        runnable = work or (lambda handle: run_task(job.kind, dict(payload or {}), handle))

        self._write(job)
        self._redis.set(_target_key(job.key), job.id)

        def run() -> None:
            _execute(job, runnable, JobHandle(job, sync=self._write))
            self._write(job)

        threading.Thread(target=run, name=f"visiofirm-local-{job.id}", daemon=True).start()
        return job

    def get(self, job_id: str) -> Job:
        record = self._read(job_id)
        if record is None:
            raise NotFound("Job not found", job_id=job_id)
        return self._load(record)

    def find(self, key: str) -> Job | None:
        job_id = self._redis.get(_target_key(key))
        if not job_id:
            return None
        record = self._read(job_id)
        return self._load(record) if record else None

    def active(self) -> list[Job]:
        jobs = []
        for name in self._redis.scan_iter(match=f"{PREFIX}:job:*", count=200):
            record = self._redis.hgetall(name)
            if record and not JobState(record["state"]).is_final:
                jobs.append(self._load(record))
        return jobs

    def cancel(self, job_id: str) -> bool:
        job = self.get(job_id)
        if job.state.is_final:
            return False
        # The worker owns the job; it polls this flag at its next checkpoint.
        self._redis.hset(_job_key(job_id), "cancel", "1")
        return True

    def shutdown(self) -> None:
        try:
            self._redis.close()
        except self._errors:  # pragma: no cover - best effort
            logger.debug("Redis close failed", exc_info=True)

    # ----------------------------------------------------------------- worker
    def is_cancelled(self, job_id: str) -> bool:
        return self._redis.hget(_job_key(job_id), "cancel") == "1"

    def requeue_stale(self) -> int:
        """Return jobs whose worker died to the queue."""
        returned = 0
        for job_id in self._redis.lrange(CLAIMED_KEY, 0, -1):
            record = self._read(job_id)
            if record is None:
                self._redis.lrem(CLAIMED_KEY, 1, job_id)
                continue
            started = float(record.get("created_at") or 0.0)
            if JobState(record["state"]).is_final:
                self._redis.lrem(CLAIMED_KEY, 1, job_id)
            elif time.time() - started > self.claim_timeout:
                self._redis.lrem(CLAIMED_KEY, 1, job_id)
                self._redis.lpush(queue_key(record.get("pool") or "default"), job_id)
                returned += 1
        if returned:
            logger.warning("Requeued %d stale job(s)", returned)
        return returned

    def claim(self, timeout: int = 5, pool: str = "default") -> Job | None:
        """Block for a job from ``pool``, moving it to the claim list atomically."""
        try:
            job_id = self._redis.blmove(queue_key(pool), CLAIMED_KEY, timeout, "RIGHT", "LEFT")
        except self._errors as exc:
            logger.error("Redis unreachable while claiming: %s", exc)
            time.sleep(1)
            return None
        if not job_id:
            return None
        record = self._read(job_id)
        if record is None:
            self._redis.lrem(CLAIMED_KEY, 1, job_id)
            return None
        return self._load(record)

    def execute(self, job: Job) -> Job:
        """Run a claimed job through its registered task."""
        from visiofirm.services.jobs import _execute

        record = self._read(job.id) or {}
        payload = json.loads(record.get("payload") or "{}")
        handle = JobHandle(
            job,
            sync=self._write,
            is_cancelled=lambda: self.is_cancelled(job.id),
        )
        _execute(job, lambda h: run_task(job.kind, payload, h), handle)
        self._write(job)
        self._redis.lrem(CLAIMED_KEY, 1, job.id)
        logger.info("Job %s (%s) %s", job.id, job.kind, job.state)
        return job


def run_worker(url: str | None = None, *, poll_timeout: int = 5, pool: str = "default") -> int:
    """Claim and execute queued jobs until interrupted.

    Returns the process exit code, so ``visiofirm worker`` can just return it.
    """
    from visiofirm.config import get_settings
    from visiofirm.services import (
        tasks,  # noqa: F401 - registers the handlers
        webhooks,
    )

    settings = get_settings()
    backend = QueueJobs(url or settings.redis_url, history_seconds=settings.job_history_seconds)

    stopping = threading.Event()

    def stop(signum: int, _frame: object) -> None:
        logger.info("Worker stopping on signal %s", signum)
        stopping.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, stop)

    logger.info("Worker ready on %s; tasks: %s", backend.url, ", ".join(registered_tasks()))
    print(f"VisioFirm worker connected to {backend.url} (pool {pool})", flush=True)
    print(f"Handling: {', '.join(registered_tasks())}", flush=True)

    webhooks.start()  # what a job changes is an event too
    backend.requeue_stale()
    while not stopping.is_set():
        job = backend.claim(timeout=poll_timeout, pool=pool)
        if job is None:
            continue
        print(f"  running {job.kind} ({job.id})", flush=True)
        backend.execute(job)
        print(f"  {job.kind} ({job.id}) -> {job.state}", flush=True)

    webhooks.stop()
    backend.shutdown()
    return 0
