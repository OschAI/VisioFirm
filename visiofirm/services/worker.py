"""The loop of a worker: it takes the jobs of the queue, one after another."""

from __future__ import annotations

import logging
import signal
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext

from visiofirm.config import get_settings
from visiofirm.services import abilities, tasks
from visiofirm.services.jobs import registered_tasks
from visiofirm.services.queue import QueueJobs
from visiofirm.services.webhooks import running

logger = logging.getLogger(__name__)


def run_worker(
    url: str | None = None,
    *,
    poll_timeout: int = 5,
    pool: str = "default",
    around: Callable[[QueueJobs], AbstractContextManager[object]] = nullcontext,
) -> int:
    """Claim and execute queued jobs until interrupted, inside ``around``: the plugins' start and shutdown.

    Returns the process exit code, so ``visiofirm worker`` can just return it.
    """
    settings = get_settings()
    backend = QueueJobs(url or settings.redis_url, history_seconds=settings.job_history_seconds)

    stopping = threading.Event()

    def stop(signum: int, _frame: object) -> None:
        logger.info("Worker stopping on signal %s", signum)
        stopping.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, stop)

    # Importing the module of tasks is what registered them.
    logger.info("Worker ready on %s; %s: %s", backend.url, tasks.__name__, ", ".join(registered_tasks()))
    print(f"VisioFirm worker connected to {backend.url} (pool {pool})", flush=True)
    print(f"Handling: {', '.join(registered_tasks())}", flush=True)

    running.start()  # what a job changes is an event too
    try:
        with around(backend):
            backend.announce(abilities.of_this_process(), pool)
            backend.requeue_stale()
            while not stopping.is_set():
                job = backend.claim(timeout=poll_timeout, pool=pool)
                if job is None:
                    continue
                print(f"  running {job.kind} ({job.id})", flush=True)
                try:
                    backend.execute(job)
                except backend.unavailable as exc:  # the job is found when it has been silent for long
                    logger.error("Redis unreachable during job %s (%s): %s", job.id, job.kind, exc)
                    continue
                print(f"  {job.kind} ({job.id}) -> {job.state}", flush=True)
            running.stop()
    finally:
        running.stop()
        backend.shutdown()
    return 0
