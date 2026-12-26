"""Which backend runs the jobs, as the configuration says."""

from __future__ import annotations

import logging

from visiofirm.config import Settings, get_settings
from visiofirm.services.jobs import JobBackend
from visiofirm.services.local_jobs import InProcessJobs
from visiofirm.services.queue import QueueJobs, QueueUnavailable

logger = logging.getLogger(__name__)


def create_job_backend(settings: Settings | None = None) -> JobBackend:
    """Build the backend named by configuration.

    Falls back to in-process with a warning rather than refusing to start: a
    platform that cannot reach Redis should still serve annotation work.
    """
    settings = settings or get_settings()
    if settings.job_backend == "redis":
        try:
            backend = QueueJobs(settings.redis_url, history_seconds=settings.job_history_seconds)
            logger.info("Job backend: redis at %s", backend.url)
            return backend
        except QueueUnavailable as exc:
            logger.error(
                "Redis job backend unavailable (%s); falling back to in-process. "
                "Install with: pip install 'visiofirm[queue]'",
                exc,
            )
    return InProcessJobs(max_workers=settings.job_workers, history=settings.job_history)
