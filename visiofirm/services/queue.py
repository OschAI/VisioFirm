"""Redis-backed job queue.

The platform process enqueues; one or more ``visiofirm worker`` processes
claim and execute.  That is what lets the model stack live on a GPU box while
the API stays a container without torch, and what lets pre-annotation survive a
platform restart.

Every job is in one place at any moment: it moves from ``queue`` to ``claimed``
in one step, and stays there until it is done. So one whose process ended is
found there, by any process of the installation, and goes back to the queue or
is marked as failed: :meth:`QueueJobs.requeue_stale`.

``redis`` is an optional dependency (``pip install 'visiofirm[queue]'``); the
import lives in the constructor so importing this module never costs anything.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from collections.abc import Mapping
from functools import partial
from typing import TYPE_CHECKING

from pydantic import JsonValue

from visiofirm.core.addresses import shown
from visiofirm.db.engine import only_while_held
from visiofirm.errors import Conflict, NotFound, VisioFirmError
from visiofirm.observability.incidents.places import Where
from visiofirm.observability.incidents.recording import record_exception
from visiofirm.services.job_claims import CLAIMED_KEY, Claims, Keeper, job_key, put, read, text
from visiofirm.services.job_records import dump_job, load_job
from visiofirm.services.job_running import execute, mark_lost
from visiofirm.services.jobs import (
    Job,
    JobBackend,
    JobCancelled,
    JobHandle,
    JobResult,
    JobState,
    JobWork,
    Right,
    run_task,
)
from visiofirm.services.worker_roster import Abilities, Roster

if TYPE_CHECKING:
    from redis import Redis
    from redis.client import Pipeline

logger = logging.getLogger(__name__)

PREFIX = "visiofirm"
QUEUE_KEY = f"{PREFIX}:queue"
# A job that ends the process which runs it, by the memory that it takes, say, is started this often.
MOST_RUNS = 3


def queue_key(pool: str = "default") -> str:
    return QUEUE_KEY if pool in ("", "default") else f"{QUEUE_KEY}:{pool}"


def route(kind: str, payload: Mapping[str, JsonValue] | None) -> tuple[str, int]:
    """The pool and priority for a job: a plugin's router decides (GPU pools,
    per-org priorities); without one there is one pool and one priority."""
    from visiofirm.plugins import registry

    if registry.job_router is None:
        return "default", 0
    try:
        pool, priority = registry.job_router(kind, dict(payload or {}))
    except Exception as exc:  # whatever a plugin's router does, the job is not lost
        logger.exception("Job router failed for %s; using the default pool", kind)
        record_exception("job", exc, culprit="job router", where=Where(context={"kind": kind}))
        return "default", 0
    return pool or "default", int(priority or 0)


def _target_key(key: str) -> str:
    return f"{PREFIX}:target:{key}"


class QueueUnavailable(VisioFirmError):
    """Redis was named as the job backend but cannot be reached."""

    status_code = 503
    code = "queue_unavailable"


class _Silence(BaseException):
    """Nobody says whether the run may go on. No ``Exception``, or it would go on without each image in turn."""


# Seconds. Longer than a worker waits for a job, during which Redis says nothing: redis-py 8 gives up
# after 5 unless told, and an idle worker took that for an outage.
ANSWERS_WITHIN = 30
# Before each transaction of a job it is asked whether the job is still this process's: again and again for so
# long, each time for the shorter while.
ASKS_FOR = 30.0
ANSWERS_BRIEFLY_WITHIN = 3


class QueueJobs(JobBackend):
    """Jobs tracked in Redis and executed by separate worker processes."""

    def __init__(
        self,
        url: str = "redis://localhost:6379/0",
        *,
        history_seconds: int = 3600,
        beat_seconds: float = 15.0,
    ) -> None:
        try:
            from redis import Redis
            from redis.backoff import NoBackoff
            from redis.exceptions import ConnectionError, RedisError
            from redis.retry import Retry
        except ImportError as exc:
            raise QueueUnavailable(
                "The redis job backend needs the 'queue' extra",
                hint="pip install 'visiofirm[queue]'",
            ) from exc

        self._errors = RedisError
        self.unavailable = (RedisError,)
        self.url = shown(url)
        try:
            self._redis: Redis = Redis.from_url(url, decode_responses=True, socket_timeout=ANSWERS_WITHIN)
            self._brief: Redis = Redis.from_url(
                url,
                decode_responses=True,
                socket_timeout=ANSWERS_BRIEFLY_WITHIN,
                socket_connect_timeout=ANSWERS_BRIEFLY_WITHIN,
                # A connection that ended while idle is made anew.
                retry=Retry(NoBackoff(), 1, supported_errors=(ConnectionError,)),
            )
            self._redis.ping()
            self._take_in_unlisted()
        except (RedisError, ValueError) as exc:
            # An address that cannot be read is quoted in the error.
            cause = str(exc) if isinstance(exc, RedisError) else "The address cannot be read"
            raise QueueUnavailable("Cannot reach Redis", url=self.url, cause=cause) from exc

        self.history_seconds = history_seconds
        self.claims = Claims(self._redis, brief=self._brief, every=beat_seconds)
        self._roster = Roster(self._redis, self.claims.me, every=beat_seconds)
        self._keeper = Keeper(self._look_after, every=beat_seconds)

    # ----------------------------------------------------------------- records
    def _write(self, job: Job) -> None:
        self.claims.write(job, lambda pipe: put(pipe, job.id, dump_job(job)))

    def _finish(self, job: Job) -> None:
        """The outcome, and the job is claimed no more; finished jobs expire instead of accumulating."""

        def done(pipe: Pipeline) -> None:
            put(pipe, job.id, dump_job(job))
            pipe.expire(job_key(job.id), self.history_seconds)
            pipe.expire(_target_key(job.key), self.history_seconds)
            pipe.lrem(CLAIMED_KEY, 1, job.id)

        self.claims.write(job, done)

    # ---------------------------------------------------------------- backend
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
        """Enqueue a job for a worker to claim.

        A job with no payload cannot cross a process boundary, so it runs here
        instead -- correct, but not distributed.  Submit with ``payload=`` and
        a registered task to get it off this process.
        """
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, key=key, project=project, right=right)

        if payload is None:
            # No payload means nothing a worker could rebuild the job from, so
            # it runs here.  Correct, just not distributed.
            logger.warning(
                "Job %s (%s) has no payload; running it in this process. "
                "Submit with payload= to hand it to a worker.",
                job.id,
                kind,
            )
            return self._run_locally(job, work)

        # Deliberately not checked against the local task registry: requiring
        # the handler here would make the platform import the model stack it
        # was split apart to avoid.  A worker without the handler fails the job
        # with a typed error naming the kind, which is the right place to learn
        # about a version skew.

        pool, priority = route(kind, payload)
        record = {"payload": json.dumps(dict(payload)), "pool": pool}
        self._put(job, record, onto=queue_key(pool), first=priority > 0)
        logger.info("Queued job %s (%s) for %s on pool %s", job.id, kind, key, pool)
        return job

    def _put(self, job: Job, record: Mapping[str, str], *, onto: str, first: bool = False) -> None:
        """Onto a list, with its record, in one step; refused while there is a live job for its target."""

        def attempt(pipe: Pipeline) -> None:
            existing = self.find(job.key)
            if existing is not None and not existing.state.is_final:
                raise Conflict("A job is already running for this target", key=job.key, job_id=existing.id)
            pipe.multi()
            put(pipe, job.id, {**dump_job(job), **record})
            pipe.set(_target_key(job.key), job.id)
            # Workers take from the right: urgent work jumps the line.
            (pipe.rpush if first else pipe.lpush)(onto, job.id)

        self._redis.transaction(attempt, _target_key(job.key))

    def _run_locally(self, job: Job, work: JobWork | None) -> Job:
        """Execute an undistributable job on the submitting process."""
        if work is None:
            raise NotFound("A job needs either work or a payload", kind=job.kind, key=job.key)

        self._put(job, self.claims.marks(), onto=CLAIMED_KEY)
        threading.Thread(
            target=self._run, args=(job, work), name=f"visiofirm-local-{job.id}", daemon=True
        ).start()
        return job

    def _run(self, job: Job, work: JobWork) -> None:
        handle = JobHandle(job, sync=self._write, is_cancelled=lambda: self.is_cancelled(job.id))

        def while_held(handle: JobHandle) -> JobResult:
            try:
                with only_while_held(partial(self._keep, job), left=partial(self._left, job)):
                    return work(handle)
            except _Silence as exc:
                raise QueueUnavailable(
                    f"The job queue did not answer for {ASKS_FOR:.0f} seconds, so the run was stopped. "
                    "What it had stored is kept; start it again for the rest."
                ) from exc

        with self.claims.running(job):
            execute(job, while_held, handle)
            self._finish(job)

    def _keep(self, job: Job) -> None:
        """Before the run stores something: not when the job was given to another process."""
        until = time.monotonic() + ASKS_FOR
        while True:
            try:
                held = self.claims.renew_at_once(job)
                break
            except self._errors as exc:
                if time.monotonic() >= until:
                    raise _Silence(job.id) from exc
                logger.warning("Redis does not answer whether job %s is still ours; asking again", job.id)
                time.sleep(0.5)
        if not held:
            raise JobCancelled(job.id)

    def _left(self, job: Job) -> float:
        """At the commit, while others may wait for it: by this process's own clock."""
        left = self.claims.left(job)
        if left <= 0:
            raise JobCancelled(job.id)
        return left

    def get(self, job_id: str) -> Job:
        record = read(self._redis, job_key(job_id))
        if not record:
            raise NotFound("Job not found", job_id=job_id)
        return load_job(record)

    def find(self, key: str) -> Job | None:
        job_id = self._redis.get(_target_key(key))
        if not job_id:
            return None
        record = read(self._redis, job_key(text(job_id)))
        return load_job(record) if record else None

    def active(self) -> list[Job]:
        jobs = []
        for name in self._redis.scan_iter(match=f"{PREFIX}:job:*", count=200):
            record = read(self._redis, text(name))
            if record and not JobState(record["state"]).is_final:
                jobs.append(load_job(record))
        return jobs

    def cancel(self, job_id: str) -> bool:
        job = self.get(job_id)
        if job.state.is_final:
            return False
        # The worker owns the job; it polls this flag at its next checkpoint.
        self._redis.hset(job_key(job_id), "cancel", "1")
        return True

    def shutdown(self) -> None:
        self._keeper.stop()
        try:
            self._roster.leave()
            self._redis.close()
            self._brief.close()
        except self._errors:
            logger.debug("Redis close failed", exc_info=True)

    # ----------------------------------------------------------------- worker
    def announce(self, abilities: Abilities, pool: str) -> None:
        """Say what this worker can run, from now until it ends."""
        self._roster.join(abilities, pool)

    def workers(self, kind: str) -> list[Abilities]:
        pool, _ = route(kind, None)
        try:
            return self._roster.of(pool)
        except self._errors as exc:
            raise QueueUnavailable(
                "The job queue does not say which workers there are", url=self.url
            ) from exc

    def is_cancelled(self, job_id: str) -> bool:
        return self._redis.hget(job_key(job_id), "cancel") == "1"

    def _look_after(self) -> None:
        """Say that the jobs of this process are alive, and look for those whose process ended."""
        try:
            self._roster.beat()
            self.claims.beat()
            self.requeue_stale()
        except self._errors as exc:
            logger.warning("Redis unreachable while looking after the jobs: %s", exc)
        except Exception as exc:  # the next look may do better; one that ended would leave every job as it is
            logger.exception("Looking after the jobs failed")
            record_exception("job", exc, culprit="lost jobs", where=Where())

    def _take_in_unlisted(self) -> None:
        """Claim the jobs that are in no list: earlier versions left out those that the platform ran itself."""

        def attempt(pipe: Pipeline) -> None:
            listed = set(map(text, pipe.lrange(CLAIMED_KEY, 0, -1)))
            for queued in pipe.scan_iter(match=f"{QUEUE_KEY}*"):
                listed |= set(map(text, pipe.lrange(text(queued), 0, -1)))
            left = [job.id for job in self.active() if job.id not in listed]
            pipe.multi()
            if left:
                pipe.rpush(CLAIMED_KEY, *left)

        self._redis.transaction(attempt, CLAIMED_KEY)

    def requeue_stale(self) -> int:
        """Return to the queue the jobs whose process ended; those that it cannot help are marked as failed."""
        returned = 0
        for job_id in map(text, self._redis.lrange(CLAIMED_KEY, 0, -1)):
            record = read(self._redis, job_key(job_id))
            if not record or JobState(record["state"]).is_final:
                self._redis.lrem(CLAIMED_KEY, 1, job_id)
            elif since := self.claims.silent_since(job_id, record):
                if "payload" in record and int(record.get("runs") or 1) < MOST_RUNS:
                    returned += self._requeue(job_id, since, queue_key(record.get("pool") or "default"))
                else:
                    self._give_up(load_job(record), since)
        if returned:
            logger.warning("Requeued %d stale job(s)", returned)
        return returned

    def _requeue(self, job_id: str, since: str, onto: str) -> bool:
        def back(pipe: Pipeline) -> None:
            pipe.hset(job_key(job_id), "state", JobState.PENDING.value)
            pipe.hdel(job_key(job_id), "holder", "alive_at")
            pipe.lrem(CLAIMED_KEY, 1, job_id)
            pipe.lpush(onto, job_id)

        return self.claims.take_from(job_id, since, back)

    def _give_up(self, job: Job, since: str) -> None:
        """Hold it first, so that one process files the incident, and another does if this one ends meanwhile."""
        if self.claims.take_from(job.id, since, lambda pipe: put(pipe, job.id, self.claims.marks())):
            mark_lost(job)
            self._finish(job)

    def claim(self, timeout: int = 5, pool: str = "default") -> Job | None:
        """Block for a job from ``pool``, moving it to the claim list atomically."""
        try:
            moved = self._redis.blmove(queue_key(pool), CLAIMED_KEY, timeout, "RIGHT", "LEFT")
            if not moved:
                return None
            job_id = text(moved)
            record = read(self._redis, job_key(job_id))
            if not record:
                self._redis.lrem(CLAIMED_KEY, 1, job_id)
                return None
            return load_job(record) if self.claims.take(job_id) else None
        except self._errors as exc:
            logger.error("Redis unreachable while claiming: %s", exc)
            time.sleep(1)
            return None

    def execute(self, job: Job) -> Job:
        """Run a claimed job through its registered task."""
        record = read(self._redis, job_key(job.id))
        payload = json.loads(record.get("payload") or "{}")
        self._run(job, partial(run_task, job.kind, payload))
        logger.info("Job %s (%s) %s", job.id, job.kind, job.state)
        return job
