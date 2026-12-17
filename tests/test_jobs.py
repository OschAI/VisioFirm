"""Job backend behaviour, shared by both implementations.

The contract matters more than either implementation: swapping
``VISIOFIRM_JOB_BACKEND`` must not change what callers observe, so the
behavioural tests run against whichever backends are available.
"""

from __future__ import annotations

import ast
import threading
import time
from pathlib import Path

import pytest

from visiofirm.errors import Conflict, NotFound, ValidationFailed
from visiofirm.services.jobs import (
    JOB_FAILED,
    InProcessJobs,
    JobBackend,
    JobHandle,
    JobRegistry,
    JobState,
    registered_tasks,
    run_task,
    task,
)


def _settle(backend: JobBackend, job_id: str, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = backend.get(job_id)
        if current.state.is_final:
            return current
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} never finished (state={backend.get(job_id).state})")


@pytest.fixture
def backend():
    jobs = InProcessJobs(max_workers=2, history=3)
    yield jobs
    jobs.shutdown()


def test_registry_alias_is_the_in_process_backend():
    """The pre-split name still resolves, so existing imports keep working."""
    assert JobRegistry is InProcessJobs
    assert issubclass(InProcessJobs, JobBackend)


def test_job_runs_and_reports_progress(backend):
    def work(handle: JobHandle) -> dict[str, int]:
        for step in range(1, 4):
            handle.raise_if_cancelled()
            handle.progress(step * 30, f"step {step}")
        return {"steps": 3}

    job = backend.submit("demo", "demo:one", work)
    finished = _settle(backend, job.id)
    assert finished.state is JobState.COMPLETED
    assert finished.progress == 100.0
    assert finished.result == {"steps": 3}
    assert finished.detail == "step 3"


def test_one_live_job_per_key(backend):
    def slow(handle: JobHandle) -> None:
        time.sleep(0.4)

    backend.submit("demo", "demo:busy", slow)
    with pytest.raises(Conflict):
        backend.submit("demo", "demo:busy", slow)


def test_failure_is_recorded_not_raised(backend, caplog):
    """A bug's own text stays in the log, under the incident id the job shows."""

    def boom(handle: JobHandle) -> None:
        raise ValueError("model exploded at /secret/path")

    job = backend.submit("demo", "demo:boom", boom)
    finished = _settle(backend, job.id)
    assert finished.state is JobState.FAILED
    # The raw exception stays in the incident; the job says only that it failed, and where to look.
    assert finished.detail == JOB_FAILED and "model exploded" not in finished.detail
    assert finished.error_code == "internal_error" and finished.incident


def test_a_deliberate_failure_keeps_its_message_and_code(backend):
    def refuse(handle: JobHandle) -> None:
        raise ValidationFailed("Project has no classes to detect")

    finished = _settle(backend, backend.submit("demo", "demo:refuse", refuse).id)
    assert finished.detail == "Project has no classes to detect"
    assert finished.error_code == "invalid_request"
    assert finished.incident is None


def test_running_out_of_gpu_memory_says_so(backend):
    class OutOfMemoryError(RuntimeError):
        """Named as torch.cuda's, which is all the job looks at."""

    def oom(handle: JobHandle) -> None:
        handle.progress(50, done=30, total=48, items="images")
        raise OutOfMemoryError("CUDA out of memory. Tried to allocate 2.00 GiB")

    finished = _settle(backend, backend.submit("demo", "demo:oom", oom).id)
    assert finished.error_code == "cuda_oom"
    assert finished.detail == "The GPU ran out of memory."
    assert finished.snapshot()["counts"] == {"done": 30, "total": 48, "items": "images"}


def test_counts_and_eta_while_running(backend):
    gate = threading.Event()

    def counted(handle: JobHandle) -> None:
        handle.progress(25, "1/4 images", done=1, total=4, items="images")
        gate.wait(5)

    job = backend.submit("demo", "demo:counts", counted)
    deadline = time.monotonic() + 5
    while backend.get(job.id).progress < 25 and time.monotonic() < deadline:
        time.sleep(0.01)
    snapshot = backend.get(job.id).snapshot()
    gate.set()
    assert snapshot["counts"] == {"done": 1, "total": 4, "items": "images"}
    assert snapshot["started_at"] is not None
    assert snapshot["eta_s"] is not None and snapshot["eta_s"] >= 0
    assert snapshot["target"] == "demo:counts"
    finished = _settle(backend, job.id)
    assert finished.snapshot()["eta_s"] is None


def test_cancellation_stops_at_the_next_checkpoint(backend):
    def forever(handle: JobHandle) -> None:
        while True:
            handle.raise_if_cancelled()
            time.sleep(0.02)

    job = backend.submit("demo", "demo:forever", forever)
    time.sleep(0.1)
    assert backend.cancel(job.id) is True
    assert _settle(backend, job.id).state is JobState.CANCELLED
    assert backend.cancel(job.id) is False, "a finished job cannot be cancelled again"


def test_history_is_bounded(backend):
    """Finished jobs are evicted; the old module-level dicts grew forever."""
    for index in range(6):
        job = backend.submit("demo", f"demo:{index}", lambda handle, n=index: n)
        _settle(backend, job.id)
    assert len(backend._jobs) <= 4


def test_unknown_job_is_not_found(backend):
    with pytest.raises(NotFound):
        backend.get("does-not-exist")
    assert backend.find("nothing:here") is None


def test_find_returns_the_latest_job_for_a_key(backend):
    first = backend.submit("demo", "demo:key", lambda handle: 1)
    _settle(backend, first.id)
    second = backend.submit("demo", "demo:key", lambda handle: 2)
    _settle(backend, second.id)
    assert backend.find("demo:key").id == second.id


# ------------------------------------------------------------- task registry


def test_shipped_tasks_are_registered():
    """A worker can only run kinds that have a handler."""
    import visiofirm.services.tasks  # noqa: F401 - registration side effect

    assert {"preannotate", "blind_trust"} <= set(registered_tasks())


def test_payload_only_submission_runs_the_registered_task(backend):
    @task("unit-test-echo")
    def _echo(handle: JobHandle, payload) -> dict:
        handle.progress(100, "echoed")
        return dict(payload)

    job = backend.submit("unit-test-echo", "echo:1", payload={"value": 7})
    assert _settle(backend, job.id).result == {"value": 7}


def test_unknown_task_kind_is_not_found():
    with pytest.raises(NotFound):
        run_task("no-such-kind", {}, JobHandle(job=None))  # type: ignore[arg-type]


def test_submission_without_work_or_payload_is_rejected(backend):
    with pytest.raises(NotFound):
        backend.submit("demo", "demo:empty")


# -------------------------------------------------------------------- config


def test_backend_selection_falls_back_when_redis_is_unreachable(monkeypatch):
    """A platform that cannot reach Redis still serves, in-process."""
    from visiofirm.config import Settings
    from visiofirm.services.jobs import create_job_backend

    settings = Settings(job_backend="redis", redis_url="redis://127.0.0.1:1/0")
    backend = create_job_backend(settings)
    assert isinstance(backend, InProcessJobs)
    backend.shutdown()


def test_default_backend_is_in_process():
    from visiofirm.config import Settings
    from visiofirm.services.jobs import create_job_backend

    backend = create_job_backend(Settings())
    assert isinstance(backend, InProcessJobs)
    backend.shutdown()


# ------------------------------------------------------------ redis-backed
#
# Skipped unless a queue is reachable, so the suite stays runnable on a laptop
# with nothing installed.  Point VISIOFIRM_TEST_REDIS at one to include them.

REDIS_URL = __import__("os").environ.get("VISIOFIRM_TEST_REDIS", "redis://localhost:6399/0")


def _queue_backend():
    pytest.importorskip("redis", reason="redis client not installed")
    from visiofirm.services.queue import QueueJobs, QueueUnavailable

    try:
        return QueueJobs(REDIS_URL, history_seconds=60)
    except QueueUnavailable as exc:
        pytest.skip(f"no queue reachable at {REDIS_URL}: {exc.detail}")


@pytest.fixture
def queue():
    backend = _queue_backend()
    backend._redis.flushdb()
    yield backend
    backend._redis.flushdb()
    backend.shutdown()


def test_enqueued_job_waits_for_a_worker(queue):
    """A submitted job stays pending until something claims it.

    This is what makes the platform independent of the workers: it can accept
    work while every worker is restarting.
    """
    job = queue.submit("unit-queue", "queue:wait", payload={"n": 1})
    assert queue.get(job.id).state is JobState.PENDING
    assert queue._redis.llen("visiofirm:queue") == 1

    claimed = queue.claim(timeout=2)
    assert claimed is not None and claimed.id == job.id


def test_worker_result_and_progress_are_visible_to_the_submitter(queue):
    @task("unit-queue-echo")
    def _echo(handle: JobHandle, payload) -> dict:
        handle.progress(42, "working")
        return {"seen": payload["value"]}

    job = queue.submit("unit-queue-echo", "queue:echo", payload={"value": "hello"})
    queue.execute(queue.claim(timeout=2))

    observed = queue.get(job.id)
    assert observed.state is JobState.COMPLETED
    assert observed.result == {"seen": "hello"}
    assert observed.progress == 100.0


def test_cancellation_crosses_the_process_boundary(queue):
    """Cancel is a flag in Redis, so it reaches a worker on another machine."""
    job = queue.submit("unit-queue-cancel", "queue:cancel", payload={})
    assert queue.cancel(job.id) is True
    assert queue.is_cancelled(job.id) is True


def test_one_live_job_per_key_across_processes(queue):
    queue.submit("unit-queue", "queue:dup", payload={})
    with pytest.raises(Conflict):
        queue.submit("unit-queue", "queue:dup", payload={})


def test_a_failing_task_is_recorded_on_the_job(queue):
    @task("unit-queue-boom")
    def _boom(handle: JobHandle, payload) -> None:
        raise ValueError("worker exploded")

    job = queue.submit("unit-queue-boom", "queue:boom", payload={})
    queue.execute(queue.claim(timeout=2))
    finished = queue.get(job.id)
    assert finished.state is JobState.FAILED
    assert finished.detail == JOB_FAILED and finished.incident
    assert finished.started_at is not None


def test_counts_cross_the_process_boundary(queue):
    @task("unit-queue-counts")
    def _counts(handle: JobHandle, payload) -> None:
        handle.progress(50, done=2, total=4, items="frames")

    job = queue.submit("unit-queue-counts", "queue:counts", payload={})
    queue.execute(queue.claim(timeout=2))
    assert queue.get(job.id).snapshot()["counts"] == {"done": 2, "total": 4, "items": "frames"}


def test_unknown_kind_fails_on_the_worker_not_the_submitter(queue):
    """The platform must be able to enqueue work it cannot itself run."""
    job = queue.submit("kind-the-platform-cannot-run", "queue:unknown", payload={})
    assert queue.get(job.id).state is JobState.PENDING, "submitter should not have run it"

    queue.execute(queue.claim(timeout=2))
    finished = queue.get(job.id)
    assert finished.state is JobState.FAILED
    assert "task registered" in (finished.detail or "").lower()


def test_stale_claims_are_requeued(queue):
    """A worker dying mid-job must not swallow the work."""
    job = queue.submit("unit-queue", "queue:stale", payload={})
    queue.claim(timeout=2)
    assert queue._redis.llen("visiofirm:claimed") == 1

    queue.claim_timeout = -1  # pretend the claim is ancient
    assert queue.requeue_stale() == 1
    assert queue._redis.llen("visiofirm:queue") == 1
    assert queue.get(job.id).state is JobState.PENDING


def test_job_router_sends_work_to_pools_and_urgent_work_first(queue, monkeypatch):
    """The plugin router picks a pool and priority; a worker only sees its pool."""
    from visiofirm.plugins import registry
    from visiofirm.services.queue import queue_key

    routes = {"slow-a": ("gpu", 0), "slow-b": ("gpu", 0), "urgent": ("gpu", 10)}
    monkeypatch.setattr(registry, "job_router", lambda kind, payload: routes[payload["name"]])
    for name in ("slow-a", "slow-b", "urgent"):
        queue.submit("echo", f"route-{name}", payload={"name": name})
    assert queue._redis.llen(queue_key("gpu")) == 3
    assert queue._redis.llen(queue_key()) == 0
    assert queue.claim(timeout=1, pool="default") is None  # a default worker sees nothing
    first = queue.claim(timeout=1, pool="gpu")
    second = queue.claim(timeout=1, pool="gpu")
    assert first.key == "route-urgent" and second.key == "route-slow-a"

    monkeypatch.setattr(registry, "job_router", lambda kind, payload: 1 / 0)  # broken router
    queue.submit("echo", "route-fallback", payload={"name": "x"})
    assert queue._redis.llen(queue_key()) == 1


def test_every_job_names_its_project():
    """A token limited to some projects is told of a job by its project, so a job may not leave it out."""
    import visiofirm

    missing = []
    for path in Path(visiofirm.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            submits = (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "submit"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            )
            if submits and "project" not in {keyword.arg for keyword in node.keywords}:
                missing.append(node.args[0].value)
    assert missing == []


def test_a_worker_sends_the_webhooks_of_its_jobs(monkeypatch):
    """What a job changes on a worker is an event like any other; nothing listened to them there."""
    import signal

    from visiofirm.db.schema import migrate
    from visiofirm.services import queue, webhooks

    migrate()
    sending: list[bool] = []

    class Backend:
        url = "redis://none"

        def __init__(self, *_: object, **__: object) -> None: ...

        def requeue_stale(self) -> None: ...

        def claim(self, **_: object) -> None:
            sending.append(webhooks._dispatcher is not None)
            signal.raise_signal(signal.SIGTERM)

        def shutdown(self) -> None: ...

    monkeypatch.setattr(queue, "QueueJobs", Backend)
    before = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        assert queue.run_worker() == 0
    finally:
        for sig, handler in before.items():
            signal.signal(sig, handler)
    assert sending == [True] and webhooks._dispatcher is None
    assert "webhook_deliver" not in registered_tasks()  # a delivery is no job, on either backend
