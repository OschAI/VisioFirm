"""Trusting a model: its confident suggestions become annotations.

from visiofirm.blindtrust import VFBlindTrust
from visiofirm.projects import VFProjects

trust = VFBlindTrust(VFProjects.get_project("MyProject"), confidence_threshold=0.5)
trust.run()  # or trust.run_threaded(), with trust.status meanwhile
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from typing_extensions import TypedDict

from visiofirm.db.repository import ProjectRepository
from visiofirm.services.annotating import proposals

logger = logging.getLogger(__name__)


class TrustStatus(TypedDict):
    status: str
    progress: int
    processed: int


class VFBlindTrust:
    """
    API for blind trust: Convert high-confidence pre-annotations to annotations.

    Args:
        project: Project instance.
        confidence_threshold: Min confidence (default 0.5).
        user_id: Optional user ID for annotations.
    """

    def __init__(
        self, project: ProjectRepository, confidence_threshold: float = 0.5, user_id: int | None = None
    ) -> None:
        self.project = project
        self.confidence_threshold = confidence_threshold
        self.user_id = user_id
        self.status = "not_started"
        self.progress = 0
        self.thread: threading.Thread | None = None
        self.processed_count = 0

    def _run_core(self) -> None:
        """Accept every proposal at or above the confidence threshold."""
        self.status, self.progress = "running", 0
        name = self.project.project.info().name
        try:
            repo = ProjectRepository.of(self.project)
            self.processed_count = proposals.trust(
                repo, user_id=self.user_id, min_confidence=self.confidence_threshold
            )
        except Exception:  # told by the status, as in a thread of its own nobody would hear of it
            logger.exception("Blind trust failed for %s", name)
            self.status = "failed"
            return
        self.status, self.progress = "completed", 100
        logger.info("Blind trust accepted %d annotations for %s", self.processed_count, name)

    def run(self) -> TrustStatus:
        """Synchronous run."""
        if self.status == "running":
            raise RuntimeError("Blind trust already running")
        self._run_core()
        return self.get_status()

    def run_threaded(self, callback: Callable[[TrustStatus], object] | None = None) -> threading.Thread:
        """Run in a background thread, invoking ``callback`` with the result.

        Accepting proposals is a single UPDATE, so there is no progress on the way to tell of.
        """
        if self.status == "running":
            raise RuntimeError("Blind trust already running")

        def worker() -> None:
            self._run_core()
            if callback:
                callback(self.get_status())

        self.thread = threading.Thread(target=worker, name=f"blind-trust-{self.project.project.info().name}")
        self.thread.start()
        return self.thread

    def get_status(self) -> TrustStatus:
        """Current status."""
        return {"status": self.status, "progress": self.progress, "processed": self.processed_count}
