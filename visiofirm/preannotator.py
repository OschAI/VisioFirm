"""VisioFirm pre-annotation API.

    from visiofirm.preannotator import VFPreAnnotator
    from visiofirm.projects import VFProjects

    proj = VFProjects.get_project('MyProject')
    VFPreAnnotator(project=proj, mode='zero-shot', dino_model='tiny').run()

Detection and persistence live in :mod:`visiofirm.services.preannotate`; this
is the user-facing wrapper that adds status tracking and an optional
background thread.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Literal, get_args

from pydantic import JsonValue
from typing_extensions import TypedDict

from visiofirm.config import DevicePreference
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.base import BOX_THRESHOLD
from visiofirm.schemas.predictions import PreannotateRequest

if TYPE_CHECKING:
    from visiofirm.db.repository import ProjectRepository

logger = logging.getLogger(__name__)

Mode = Literal["zero-shot", "custom-model", "clip"]
VALID_MODES: tuple[Mode, ...] = get_args(Mode)


class Status(TypedDict):
    status: str
    progress: float
    result: dict[str, JsonValue] | None


class VFPreAnnotator:
    """Run AI pre-annotation over a project's un-annotated images.

    Args:
        project: a Project from ``VFProjects.get_project()``, or its folder.
        mode: ``'zero-shot'``, ``'custom-model'`` or ``'clip'``.
        device: ``'auto'``, ``'cpu'``, ``'cuda'`` or ``'mps'``.
        box_threshold: detection confidence floor.
        dino_model: ``'tiny'``/``'base'`` for zero-shot, or a YOLO-World weight.
        model_path: weight name or path for ``'custom-model'``.
    """

    def __init__(
        self,
        project: ProjectRepository | str | Path,
        mode: Mode,
        device: DevicePreference = "auto",
        box_threshold: float = BOX_THRESHOLD,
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
        self.result: dict[str, JsonValue] | None = None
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
        from visiofirm.services.jobs import Job, JobCancelled, JobHandle, JobState
        from visiofirm.services.preannotate.running import run_preannotation

        repo = ProjectRepository.of(self.project)
        name = repo.project.info().name
        job = Job(id="inline", kind="preannotate", key=name, state=JobState.RUNNING)
        job._cancel = self._stop

        self.status = "running"
        self.progress = 0.0
        try:
            self.result = run_preannotation(repo, self._request, JobHandle(job))
        except JobCancelled:
            self.status, self.progress = "stopped", job.progress
        except Exception:  # reported through the status
            logger.exception("Pre-annotation failed for %s", name)
            self.status = "failed"
        else:
            self.status, self.progress = "completed", 100.0
            logger.info("Pre-annotation completed for %s: %s", name, self.result)

    def run(self) -> Status:
        """Run synchronously, blocking until finished."""
        if self.status == "running":
            raise RuntimeError("Pre-annotation already running")
        self._run_core()
        return self.get_status()

    def run_threaded(self, callback: Callable[[Status], None] | None = None) -> threading.Thread:
        """Run in a background thread; ``callback`` receives the final status."""
        if self.status == "running":
            raise RuntimeError("Pre-annotation already running")

        def worker() -> None:
            self._run_core()
            if callback:
                callback(self.get_status())

        self.thread = threading.Thread(target=worker, name="preannotate")
        self.thread.start()
        return self.thread

    def get_status(self) -> Status:
        return {"status": self.status, "progress": round(self.progress, 1), "result": self.result}

    def stop(self) -> None:
        """Ask a running pass to stop at the next image."""
        self._stop.set()
