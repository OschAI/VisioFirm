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
import queueing

from visiofirm.errors import Conflict, NotFound, ValidationFailed
from visiofirm.services.job_backends import create_job_backend
from visiofirm.services.job_running import JOB_FAILED
from visiofirm.services.jobs import Job, JobBackend, JobHandle, JobState, registered_tasks, run_task, task
from visiofirm.services.local_jobs import InProcessJobs

queue = queueing.queue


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
    over = threading.Event()

    def busy(handle: JobHandle) -> None:
        over.wait(60)

    backend.submit("demo", "demo:busy", busy)
    with pytest.raises(Conflict):
        backend.submit("demo", "demo:busy", busy)
    over.set()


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
    assert finished.detail.startswith("The GPU ran out of memory. What helps: run it again on the CPU")
    assert finished.snapshot()["counts"] == {"done": 30, "total": 48, "items": "images"}


def test_counts_and_eta_while_running(backend):
    gate = threading.Event()

    def counted(handle: JobHandle) -> None:
        handle.progress(25, "1/4 images", done=1, total=4, items="images")
        gate.wait(60)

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
    began = threading.Event()

    def forever(handle: JobHandle) -> None:
        began.set()
        while True:
            handle.raise_if_cancelled()
            time.sleep(0.02)

    job = backend.submit("demo", "demo:forever", forever)
    assert began.wait(30)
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

    settings = Settings(job_backend="redis", redis_url="redis://127.0.0.1:1/0")
    backend = create_job_backend(settings)
    assert isinstance(backend, InProcessJobs)
    backend.shutdown()


def test_default_backend_is_in_process():
    from visiofirm.config import Settings

    backend = create_job_backend(Settings())
    assert isinstance(backend, InProcessJobs)
    backend.shutdown()


# ------------------------------------------------------------ redis-backed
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


def test_a_job_router_that_fails_is_an_incident(queue, monkeypatch):
    """The job goes to the default pool; the administrator learns that the router is broken."""
    from visiofirm.db.incident_lists import open_count
    from visiofirm.db.schema import migrate
    from visiofirm.plugins import registry

    migrate()
    before = open_count()
    monkeypatch.setattr(registry, "job_router", lambda kind, payload: {}[f"no pool {kind} test"])
    job = queue.submit("echo", "route-incident", payload={})
    assert queue.get(job.id).state is JobState.PENDING
    assert open_count() == before + 1


def test_the_password_of_redis_is_not_shown(monkeypatch, caplog):
    pytest.importorskip("redis", reason="redis client not installed")
    from visiofirm.config import Settings
    from visiofirm.services.queue import QueueJobs, QueueUnavailable

    secret = "redis://user:hunter2@127.0.0.1:1/0"
    with pytest.raises(QueueUnavailable) as refused:
        QueueJobs(secret)
    assert refused.value.context["url"] == "redis://***@127.0.0.1:1/0"
    create_job_backend(Settings(job_backend="redis", redis_url=secret)).shutdown()
    assert "hunter2" not in caplog.text


def test_a_fault_in_the_queue_is_not_taken_for_an_outage(monkeypatch):
    from visiofirm.config import Settings
    from visiofirm.services import job_backends

    monkeypatch.setattr(job_backends, "QueueJobs", lambda *_args, **_options: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        create_job_backend(Settings(job_backend="redis"))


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


def test_a_worker_sends_the_webhooks_of_its_jobs_and_starts_the_plugins(monkeypatch):
    """What a job changes on a worker is an event like any other; nothing listened to them there.

    A plugin's object storage was switched on by its start hook, which only the server ran.
    """
    import signal
    from argparse import Namespace

    from visiofirm.cli.serve import worker
    from visiofirm.db.schema import migrate
    from visiofirm.plugins import registry
    from visiofirm.services import worker as working
    from visiofirm.services.webhooks import dispatching

    migrate()
    sending: list[bool] = []
    told: list[object] = []
    monkeypatch.setattr(
        registry, "startup", [lambda app: told.append((app.state.worker, type(app.state.jobs)))]
    )
    monkeypatch.setattr(registry, "shutdown", [lambda app: told.append("shutdown")])

    class Backend(queueing.NoQueue):
        def claim(self, **_: object) -> None:
            sending.append(dispatching._dispatcher is not None)
            told.append("claim")
            signal.raise_signal(signal.SIGTERM)

    monkeypatch.setattr(working, "QueueJobs", Backend)
    before = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        assert worker(Namespace(redis_url=None, pool="default")) == 0
    finally:
        for sig, handler in before.items():
            signal.signal(sig, handler)
    assert told == [(True, Backend), "claim", "shutdown"]
    assert sending == [True] and dispatching._dispatcher is None
    assert "webhook_deliver" not in registered_tasks()  # a delivery is no job, on either backend


def test_an_idle_worker_waits_longer_for_redis_than_for_a_job(monkeypatch):
    """redis-py 8 gives up reading after 5 seconds, as long as a worker waits: it logged an outage each time."""
    import inspect

    redis = pytest.importorskip("redis")
    from visiofirm.services import queue, worker

    monkeypatch.setattr(redis.Redis, "ping", lambda _self: True)
    monkeypatch.setattr(queue.QueueJobs, "_take_in_unlisted", lambda self: None)
    jobs = queue.QueueJobs("redis://nowhere.test:6379/0")
    jobs.shutdown()  # its thread; what it was made with is still there to be read
    waits = inspect.signature(worker.run_worker).parameters["poll_timeout"].default
    assert jobs._redis.connection_pool.connection_kwargs["socket_timeout"] >= 2 * waits


def test_a_finished_job_expires_with_its_target(queue):
    """As long after its end as the history is kept."""
    job = queue.submit("unit-expires", "queue:expires", payload={})
    names = [f"visiofirm:job:{job.id}", "visiofirm:target:queue:expires"]
    assert [queue._redis.ttl(name) for name in names] == [-1, -1]
    queue.execute(queue.claim(timeout=2))
    assert all(0 < queue._redis.ttl(name) <= queue.history_seconds for name in names)


@pytest.mark.parametrize(
    "address",
    [
        "redis://127.0.0.1:1/0?password=hunter2",
        "redis://:hunter2/x@127.0.0.1:1/0",
        "redis://user:pa:hunter2@127.0.0.1:1/0",
        "redis://user:hunter2@x@127.0.0.1:1/0",
        "redis://127.0.0.1:1/0?password=a@hunter2",
        "hunter2",
    ],
)
def test_no_part_of_the_password_of_redis_is_shown(address, caplog):
    from visiofirm.config import Settings
    from visiofirm.services.queue import QueueJobs, QueueUnavailable

    with pytest.raises(QueueUnavailable) as refused:
        QueueJobs(address)
    assert "hunter2" not in str(refused.value.context)
    create_job_backend(Settings(job_backend="redis", redis_url=address)).shutdown()
    assert "hunter2" not in caplog.text


def test_a_worker_waits_for_redis_when_it_goes_away_during_a_job(monkeypatch):
    import signal

    from visiofirm.db.schema import migrate
    from visiofirm.services import worker

    migrate()
    claimed = []

    class Backend(queueing.NoQueue):
        unavailable = (ConnectionError,)

        def claim(self, **_: object) -> Job | None:
            claimed.append(True)
            if len(claimed) == 2:
                signal.raise_signal(signal.SIGTERM)
                return None
            return Job(id="1", kind="unit", key="unit:1")

        def execute(self, _job: Job) -> None:
            raise ConnectionError("cut")

    monkeypatch.setattr(worker, "QueueJobs", Backend)
    before = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        assert worker.run_worker() == 0
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
    assert len(claimed) == 2
