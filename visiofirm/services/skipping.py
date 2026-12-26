"""The pictures a run goes on without: which, why, and what its job says of them at the end."""

from __future__ import annotations

import collections
from dataclasses import dataclass, field

from visiofirm.errors import AllLeftOut, VisioFirmError
from visiofirm.services import job_running
from visiofirm.services.jobs import Job, JobHandle

# So many names and reasons are told; the rest is counted.
NAMED = 20
REASONS = 3


@dataclass(slots=True)
class Skipped:
    names: list[str] = field(default_factory=list)
    reasons: collections.Counter[str] = field(default_factory=collections.Counter)
    incident: str | None = None

    def add(self, job: Job, name: str, exc: Exception) -> None:
        """Without ``name``, because of ``exc``: an incident the first time, unless it is the picture's fault."""
        if isinstance(exc, VisioFirmError):
            reason, expected = exc.detail, exc.status_code < 500
        else:
            reason, expected = f"an unexpected error ({type(exc).__name__})", False
        if reason not in self.reasons and not expected:
            incident = job_running.file_incident(job, exc)
            self.incident = self.incident or incident
        self.names.append(name)
        self.reasons[reason] += 1

    def tell(self, handle: JobHandle, total: int) -> None:
        """The last word of a run: what it went on without. One that left out everything has failed."""
        if not self.names:
            return
        told = self.reasons.most_common(REASONS)
        why = "; ".join(f"{reason.rstrip('.')} ({count})" for reason, count in told)
        more = len(self.names) - sum(count for _, count in told)
        rest = f"; other reasons ({more})" if more else ""
        said = f"{len(self.names)} of {total} images left out: {why}{rest}"
        if len(self.names) == total:
            handle.job.incident = self.incident
            raise AllLeftOut(said)
        handle.progress(100, said)
