"""The job queue on a Redis for tests; without one, the tests that need it are skipped."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator

import pytest

from visiofirm.services.queue import QueueJobs, QueueUnavailable

SERVER = os.environ.get("VISIOFIRM_TEST_REDIS", "redis://localhost:6399/0").rpartition("/")[0]
# Each test empties the queue: those that run at the same time have a database of Redis each.
REDIS_URL = f"{SERVER}/{os.environ.get('PYTEST_XDIST_WORKER', 'gw0').removeprefix('gw')}"
# Its thread looks after the jobs when a test says so, and not in between.
NEVER = 3600.0


@pytest.fixture
def queue() -> Iterator[QueueJobs]:
    pytest.importorskip("redis", reason="redis client not installed")
    try:
        backend = QueueJobs(REDIS_URL, history_seconds=60, beat_seconds=NEVER)
    except QueueUnavailable as exc:
        pytest.skip(f"no queue reachable at {REDIS_URL}: {exc.detail}")
    backend._redis.flushdb()
    yield backend
    backend._redis.flushdb()
    backend.shutdown()


class NoQueue:
    """What a worker asks of its queue, for a test that says which jobs there are with ``claim``."""

    url = "redis://none"

    def __init__(self, *_: object, **__: object) -> None: ...

    def announce(self, *_: object) -> None: ...

    def requeue_stale(self) -> None: ...

    def shutdown(self) -> None: ...


def wait_for_local(job_id: str) -> None:
    """Until the thread that this process runs the job on has ended."""
    for thread in threading.enumerate():
        if thread.name == f"visiofirm-local-{job_id}":
            thread.join(60)
