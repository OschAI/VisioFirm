# Written by tools/sync_sdk.py from visiofirm/sdk/_async/jobs.py: edit that file, then run the script again.
"""Background jobs: their status, and waiting for them."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import TYPE_CHECKING

from pydantic import JsonValue

from visiofirm.errors import VisioFirmError
from visiofirm.schemas.base import JobStatus
from visiofirm.sdk._shared import TERMINAL, JobProgress, failure, progress_of, until
from visiofirm.sdk.models import one

if TYPE_CHECKING:
    from visiofirm.sdk._sync.client import Client


class Job:
    """A background job. Poll with :meth:`status`, follow with :meth:`events`, or block with :meth:`wait`."""

    TERMINAL = TERMINAL  # the states that do not change any more, as 1.6 named them

    def __init__(self, client: Client, job_id: str) -> None:
        self.client = client
        self.id = job_id

    def __repr__(self) -> str:
        return f"Job({self.id!r})"

    def status(self) -> JobStatus:
        return one(JobStatus, self.client._call("GET", "/jobs/{job_id}", {"job_id": self.id}))

    def cancel(self) -> JobStatus:
        return one(JobStatus, self.client._call("DELETE", "/jobs/{job_id}", {"job_id": self.id}))

    def events(self, *, timeout: float = 3600.0, poll: float = 1.0) -> Iterator[JobStatus]:
        """Each new status of the job, as it changes, until it finishes; the final one included.

        ``for status in job.events(): print(status.counts)`` shows a run as it
        goes. A failed job ends the stream with its failed status; it does not raise.
        """
        deadline = time.monotonic() + timeout
        last: dict[str, JsonValue] | None = None
        while True:
            current = self.status()
            seen = current.model_dump(mode="json", exclude={"eta_s"})  # the estimate moves on every poll
            if seen != last:
                last = seen
                yield current
            if current.state in TERMINAL:
                return
            if time.monotonic() > deadline:
                raise TimeoutError(f"Job {self.id} did not finish within {timeout}s")
            self.client._pause(until(deadline, poll))

    def wait(self, *, timeout: float = 3600.0, poll: float = 1.0, progress: JobProgress = False) -> JobStatus:
        """Block until the job finishes and return its final status.

        A failed job raises, so callers do not have to remember to check
        ``state``. ``progress=True`` draws a bar; a function is called with
        each status polled.
        """
        deadline = time.monotonic() + timeout
        with progress_of(progress is True, 100, self.id, unit="%") as advance:
            shown = 0
            while True:
                current = self.status()
                advance(int(current.progress) - shown)
                shown = int(current.progress)
                if callable(progress):
                    progress(current)
                if current.state in TERMINAL:
                    if current.state == "failed":
                        raise VisioFirmError(current.detail or "Job failed", **failure(current))
                    return current
                if time.monotonic() > deadline:
                    raise TimeoutError(f"Job {self.id} did not finish within {timeout}s")
                self.client._pause(until(deadline, poll))
