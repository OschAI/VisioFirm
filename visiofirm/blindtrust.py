# visiofirm/blindtrust.py
"""
VisioFirm BlindTrust API Module

This module provides a Pythonic interface for blind trust conversion, mirroring routes/annotation.py.
It converts pre-annotations (above threshold) to official annotations.

Usage:
    from visiofirm.blindtrust import VFBlindTrust
    from visiofirm.projects import VFProjects

    proj = VFProjects.get_project('MyProject')
    blind_trust = VFBlindTrust(
        project=proj,
        confidence_threshold=0.5,
        user_id=None  # Optional, for auditing
    )
    blind_trust.run()  # Synchronous; returns processed count
    # Or: blind_trust.run_threaded()

    # Status: blind_trust.status, blind_trust.progress
"""

import logging
import threading

logger = logging.getLogger(__name__)


class VFBlindTrust:
    """
    API for blind trust: Convert high-confidence pre-annotations to annotations.

    Args:
        project: Project instance.
        confidence_threshold: Min confidence (default 0.5).
        user_id: Optional user ID for annotations.
    """

    def __init__(self, project, confidence_threshold=0.5, user_id=None):
        self.project = project
        self.confidence_threshold = confidence_threshold
        self.user_id = user_id
        self.status = "not_started"
        self.progress = 0
        self.thread = None
        self.processed_count = 0

    def _run_core(self):
        """Accept every proposal at or above the confidence threshold.

        One UPDATE through the repository: promoting a proposal is now a
        confidence flip on the row, not a copy between two tables.
        """
        from visiofirm.db.repository import ProjectRepository
        from visiofirm.services import annotating

        try:
            self.status = "running"
            self.progress = 0

            repo = ProjectRepository.of(self.project)
            self.processed_count = annotating.trust(
                repo, user_id=self.user_id, min_confidence=self.confidence_threshold
            )
            self.progress = 100
            self.status = "completed"
            logger.info("Blind trust accepted %d annotations for %s", self.processed_count, self.project.name)
        except Exception as e:
            logger.error("Blind trust failed for %s: %s", self.project.name, e)
            self.status = "failed"
            self.progress = 0

    def run(self):
        """Synchronous run."""
        if self.status == "running":
            raise RuntimeError("Blind trust already running")
        self._run_core()
        return self.get_status()

    def run_threaded(self, callback=None):
        """Run in a background thread, invoking ``callback`` with the result.

        The old version started a *second* thread to poll ``self.progress``
        once a second.  Accepting proposals is a single UPDATE now, so there is
        no intermediate progress to observe: the worker reports once, at the
        end.
        """
        if self.status == "running":
            raise RuntimeError("Blind trust already running")

        def worker():
            self._run_core()
            if callback:
                callback(self.get_status())

        self.thread = threading.Thread(target=worker, name=f"blind-trust-{self.project.name}")
        self.thread.start()
        return self.thread

    def get_status(self):
        """Current status."""
        return {"status": self.status, "progress": self.progress, "processed": self.processed_count}
