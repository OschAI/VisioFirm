"""Running a job's work, and recording on the job how it ended."""

from __future__ import annotations

import logging
from time import time

from visiofirm.accounts import tokens
from visiofirm.accounts.access import open_project
from visiofirm.accounts.user import get_user_by_id, signed_in
from visiofirm.core.actor import Actor, acting_as
from visiofirm.core.scratch import full_disk
from visiofirm.errors import (
    AuthenticationFailed,
    AuthorizationFailed,
    NotFound,
    OutOfGpuMemory,
    VisioFirmError,
)
from visiofirm.inference.failures import out_of_gpu_memory
from visiofirm.observability.context import bind_request_id
from visiofirm.observability.incidents.places import Where
from visiofirm.observability.incidents.recording import record_exception
from visiofirm.plugins import ProjectAction
from visiofirm.services.jobs import Job, JobCancelled, JobHandle, JobState, JobWork, Right

logger = logging.getLogger(__name__)

_ACTIONS: dict[Right, ProjectAction | None] = {
    "write": None,
    "review": "review",
    "media": "media",
    "export": "export",
    "settings": "settings",
}

JOB_FAILED = "The job stopped on an unexpected error. The administrator can see it under Incidents."


def file_incident(job: Job, exc: Exception) -> str:
    where = Where(
        request_id=job.request_id,
        user_id=job.owner_id,
        context={"job_id": job.id, "kind": job.kind},
    )
    return record_exception("job", exc, culprit=f"job {job.kind}", where=where)


class JobLost(VisioFirmError):
    """The process that ran a job ended before the job did."""

    status_code = 500
    code = "job_lost"


def mark_lost(job: Job) -> None:
    exc = JobLost("The process that ran this job ended before the job was done. Start it again.")
    logger.error("job %s (%s) was lost with its process", job.id, job.kind)
    job.detail, job.error_code, job.incident = exc.detail, exc.code, file_incident(job, exc)
    job.state, job.finished_at = JobState.FAILED, time()


def _said(exc: VisioFirmError) -> str:
    """What failed, and what one can do about it where that is known."""
    hint = exc.context.get("hint")
    return f"{exc.detail.rstrip('.')}. What helps: {hint}" if isinstance(hint, str) else exc.detail


def _stop(job: Job, exc: VisioFirmError) -> None:
    """In the failure's own words; with an incident where it is the server that fails."""
    job.detail, job.error_code = _said(exc), exc.code
    if exc.status_code >= 500:
        logger.error("job %s (%s) failed: %s", job.id, job.kind, exc.detail)
        job.incident = file_incident(job, exc)
    else:
        logger.warning("job %s (%s) refused: %s", job.id, job.kind, exc.detail)
    job.state = JobState.FAILED


def _stop_on_full_gpu(job: Job, exc: OutOfGpuMemory) -> None:
    """Not a bug, so no incident: the run can go on on the CPU, which the error code offers."""
    logger.warning("job %s (%s) ran out of GPU memory", job.id, job.kind)
    job.detail, job.error_code = _said(exc), exc.code
    job.state = JobState.FAILED


def _require_right(job: Job) -> None:
    """Refuse a job whose owner may no longer do it: it may have waited for hours since they were let in."""
    if job.right is None:
        return
    if job.token_id is not None and tokens.is_revoked(job.token_id):
        raise AuthorizationFailed("Not started: the access token it was sent with has been revoked")
    if job.owner_id is None or job.project is None:
        return
    account = get_user_by_id(job.owner_id)
    if account is None:
        raise AuthorizationFailed("Not started: the account that asked for it is gone")
    try:
        # As the person, not as the token it came with: that one's limits were kept when it was submitted.
        with acting_as(Actor(user_id=account.id)):
            open_project(job.project, signed_in(account), write=True, action=_ACTIONS[job.right])
    except (AuthenticationFailed, AuthorizationFailed, NotFound) as exc:
        raise AuthorizationFailed(f"Not started, as you may no longer do this: {exc.detail}") from exc


def execute(job: Job, work: JobWork, handle: JobHandle) -> None:
    """Run work against a job, recording the outcome on it either way.

    A deliberate refusal keeps its client-safe message. Anything else is filed
    as an incident and the job says only that, never the raw exception text.
    """
    bind_request_id(job.request_id)
    job.state = JobState.RUNNING
    job.started_at = time()
    try:
        if handle.sync is not None:
            handle.sync(job)
        _require_right(job)
        job.result = work(handle)
        job.state = JobState.CANCELLED if handle.cancelled else JobState.COMPLETED
        if job.state is JobState.COMPLETED:
            job.progress = 100.0
    except JobCancelled:
        job.state = JobState.CANCELLED
        job.detail = "Cancelled"
    # The state goes last: whoever polls a failed job finds its incident on it.
    except OutOfGpuMemory as exc:
        _stop_on_full_gpu(job, exc)
    except VisioFirmError as exc:
        _stop(job, exc)
    except Exception as exc:  # filed as an incident, with its traceback
        if out_of_gpu_memory(exc):
            _stop_on_full_gpu(job, OutOfGpuMemory())
        elif full := full_disk(exc):
            _stop(job, full)
        else:
            logger.exception("job %s (%s) failed", job.id, job.kind)
            job.detail, job.error_code = JOB_FAILED, "internal_error"
            job.incident = file_incident(job, exc)
            job.state = JobState.FAILED
    finally:
        job.finished_at = time()
        bind_request_id(None)
