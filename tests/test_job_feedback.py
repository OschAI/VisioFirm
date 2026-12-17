"""What a job tells the people waiting on it: the API's shape, the SDK's events and wait."""

from __future__ import annotations

import asyncio
from typing import cast

import pytest
from pydantic import JsonValue

from visiofirm.errors import VisioFirmError
from visiofirm.schemas import JobStatus
from visiofirm.sdk import AsyncClient, Client, Job
from visiofirm.sdk.aio import AsyncJob
from visiofirm.services.jobs import Job as JobRecord
from visiofirm.services.jobs import JobState


def _status(state: str, progress: float, done: int | None = None, **extra: JsonValue) -> dict[str, JsonValue]:
    return {
        "id": "abc",
        "kind": "preannotate",
        "target": "preannotate:Cars",
        "state": state,
        "progress": progress,
        "detail": None,
        "result": None,
        "request_id": None,
        "started_at": 1.0,
        # The estimate moves on every poll; it alone is not a change worth reporting.
        "eta_s": 100 - progress,
        "counts": None if done is None else {"done": done, "total": 4, "items": "images"},
        "error_code": None,
        "incident": None,
        **extra,
    }


class _Scripted:
    """Answers ``GET /jobs/{job_id}`` with one status after another, as a server would."""

    def __init__(self, *statuses: dict[str, JsonValue]) -> None:
        self.statuses = list(statuses)

    def next(self, method: str, path: str, params: dict[str, str]) -> JsonValue:
        assert (method, path, params) == ("GET", "/jobs/{job_id}", {"job_id": "abc"})
        return self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]

    def _call(self, method: str, path: str, params: dict[str, str]) -> JsonValue:
        return self.next(method, path, params)

    def _pause(self, seconds: float) -> None:
        """Nothing to wait for between two scripted answers."""


class _AsyncScripted(_Scripted):
    async def _call(self, method: str, path: str, params: dict[str, str]) -> JsonValue:  # type: ignore[override]
        return self.next(method, path, params)

    async def _pause(self, seconds: float) -> None:  # type: ignore[override]
        """Nothing to wait for between two scripted answers."""


def _job(*statuses: dict[str, JsonValue]) -> Job:
    return Job(cast(Client, _Scripted(*statuses)), "abc")


def test_snapshot_fits_the_api_schema():
    record = JobRecord(id="abc", kind="track", key="track:Cars:1", owner_id=1)
    record.state, record.progress = JobState.RUNNING, 40.0
    record.done, record.total, record.items = 2, 5, "frames"
    status = JobStatus(**record.snapshot())
    assert status.counts is not None and (status.counts.done, status.counts.total) == (2, 5)
    assert status.target == "track:Cars:1"


def test_events_yield_each_change_once_and_the_final_status():
    job = _job(
        _status("running", 25, 1),
        _status("running", 25, 1, eta_s=70.0),
        _status("running", 50, 2),
        _status("completed", 100, 4),
    )
    assert [s.counts.done for s in job.events(poll=0) if s.counts] == [1, 2, 4]


def test_async_events_follow_the_same_rule():
    client = _AsyncScripted(
        _status("running", 25, 1), _status("running", 25, 1), _status("completed", 100, 4)
    )
    job = AsyncJob(cast(AsyncClient, client), "abc")

    async def collect() -> list[str]:
        return [s.state async for s in job.events(poll=0)]

    assert asyncio.run(collect()) == ["running", "completed"]


def test_wait_reports_progress_and_returns_the_final_status():
    progress: list[float] = []
    final = _job(_status("running", 50, 2), _status("completed", 100, 4)).wait(
        poll=0, progress=lambda s: progress.append(s.progress)
    )
    assert progress == [50, 100]
    assert final.state == "completed" and final.counts is not None and final.counts.done == 4


def test_a_failed_job_raises_with_its_code_and_incident():
    job = _job(
        _status(
            "failed",
            60,
            3,
            detail="The GPU ran out of memory.",
            error_code="cuda_oom",
            incident="0123456789ab",
        )
    )
    with pytest.raises(VisioFirmError) as raised:
        job.wait(poll=0)
    assert raised.value.detail == "The GPU ran out of memory."
    assert raised.value.context["error_code"] == "cuda_oom"
    assert raised.value.context["incident"] == "0123456789ab"
