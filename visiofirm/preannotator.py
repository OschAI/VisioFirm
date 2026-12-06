"""VisioFirm pre-annotation API.

    from visiofirm.preannotator import VFPreAnnotator
    from visiofirm.projects import VFProjects

    proj = VFProjects.get_project('MyProject')
    VFPreAnnotator(project=proj, mode='zero-shot', dino_model='tiny').run()

Detection and persistence live in :mod:`visiofirm.services.preannotate`; this
is the user-facing wrapper that adds status tracking and an optional
background thread.  It previously drove a separate ``PreAnnotator`` class that
owned its own sqlite connection and embedded the pre-1.4 table layout.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from visiofirm.errors import ValidationFailed
from visiofirm.schemas import PreannotateRequest

logger = logging.getLogger(__name__)

VALID_MODES = ("zero-shot", "custom-model", "clip")


class VFPreAnnotator:
    """Run AI pre-annotation over a project's un-annotated images.

    Args:
        project: a Project from ``VFProjects.get_project()``.
        mode: ``'zero-shot'``, ``'custom-model'`` or ``'clip'``.
        device: ``'auto'``, ``'cpu'``, ``'cuda'`` or ``'mps'``.
        box_threshold: detection confidence floor.
        dino_model: ``'tiny'``/``'base'`` for zero-shot, or a YOLO-World weight.
        model_path: weight name or path for ``'custom-model'``.
    """

    def __init__(
        self,
        project: Any,
        mode: str,
        device: str = "auto",
        box_threshold: float = 0.2,
        dino_model: str = "tiny",
        model_path: str = "yolov10x.pt",
    ) -> None:
        if mode not in VALID_MODES:
            raise ValidationFailed(f"mode must be one of {VALID_MODES}", mode=mode)

        self.project = project
        self.mode = mode
        self.device = device
        self.box_threshold = box_threshold
        self.dino_model = dino_model
        self.model_path = model_path
        self.status = "not_started"
        self.progress = 0.0
        self.result: dict[str, int] | None = None
        self.thread: threading.Thread | None = None
        self._stop = threading.Event()

    @property
    def _request(self) -> PreannotateRequest:
        model = self.model_path if self.mode == "custom-model" else self.dino_model
        return PreannotateRequest(
            mode=self.mode, model=model, device=self.device, box_threshold=self.box_threshold
        )

    def _run_core(self) -> None:
        from visiofirm.db.repository import ProjectRepository
        from visiofirm.services.jobs import Job, JobHandle, JobState
        from visiofirm.services.preannotate import run_preannotation

        job = Job(id="inline", kind="preannotate", key=self.project.name, state=JobState.RUNNING)
        job._cancel = self._stop
        handle = JobHandle(job)

        self.status = "running"
        self.progress = 0.0
        try:
            repo = ProjectRepository.of(self.project)
            self.result = run_preannotation(repo, self._request, handle)
            self.progress = job.progress if self._stop.is_set() else 100.0
            self.status = "stopped" if self._stop.is_set() else "completed"
            logger.info("Pre-annotation %s for %s: %s", self.status, self.project.name, self.result)
        except Exception:  # noqa: BLE001 - reported through status
            logger.exception("Pre-annotation failed for %s", self.project.name)
            self.status = "failed"
            self.progress = 0.0

    def run(self) -> dict[str, Any]:
        """Run synchronously, blocking until finished."""
        if self.status == "running":
            raise RuntimeError("Pre-annotation already running")
        self._run_core()
        return self.get_status()

    def run_threaded(self, callback: Callable[[dict], None] | None = None) -> threading.Thread:
        """Run in a background thread.

        ``callback`` receives the final status; the previous implementation
        spawned a second thread purely to poll progress once a second.
        """
        if self.status == "running":
            raise RuntimeError("Pre-annotation already running")

        def worker() -> None:
            self._run_core()
            if callback:
                callback(self.get_status())

        self.thread = threading.Thread(target=worker, name=f"preannotate-{self.project.name}")
        self.thread.start()
        return self.thread

    def get_status(self) -> dict[str, Any]:
        return {"status": self.status, "progress": round(self.progress, 1), "result": self.result}

    def stop(self) -> None:
        """Ask a running pass to stop at the next image."""
        self._stop.set()
