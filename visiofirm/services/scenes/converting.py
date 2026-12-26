"""Converting an uploaded scene, now or in a job, and levelling it on another up."""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from visiofirm.core.arrays import Floats
from visiofirm.core.scratch import full_disk
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import ImageRecord, SceneUp, UpAxis
from visiofirm.errors import ValidationFailed
from visiofirm.storage import BorrowedFiles, thumbnail_path

if TYPE_CHECKING:
    from visiofirm.services.jobs import Job, JobBackend
from visiofirm.services.scenes.levelling import FLIP, rotation_for
from visiofirm.services.scenes.reading import read_scene
from visiofirm.services.scenes.stored import (
    SceneHeader,
    converted_path,
    failure_path,
    is_current,
    read_header,
    read_positions,
    read_preview,
    write_scene,
)
from visiofirm.services.scenes.support import require_scene, require_support
from visiofirm.services.scenes.views import write_thumbnail

logger = logging.getLogger(__name__)


def current_path(repo: ProjectRepository, image_id: int) -> Path:
    """A scene's converted file, converting it now when it is missing or from an older version."""
    path = converted_path(repo, image_id)
    if not path.is_file() or not is_current(path):
        convert(repo, image_id)
    return path


def scene_points(repo: ProjectRepository, filename: str) -> tuple[ImageRecord, SceneHeader, Floats]:
    """A scene, its header and its stored points (offsets from the origin, in the file's frame)."""
    image = require_scene(repo, filename)
    converted = current_path(repo, image.image_id)
    return image, read_header(converted), read_positions(converted)


def _note_failure(failed: Path, message: str) -> None:
    failed.parent.mkdir(parents=True, exist_ok=True)
    failed.write_text(message, encoding="utf-8")


def convert(repo: ProjectRepository, image_id: int, up_axis: UpAxis = "auto") -> SceneHeader:
    """Convert one scene of ``repo`` and draw its thumbnail.

    A conversion that fails, however it fails, leaves a note saying why,
    which the viewer shows instead of asking for a conversion again.
    """
    image = repo.images.get(image_id)
    files = BorrowedFiles()  # the viewer reads what is made of the upload, so no copy of it has to stay
    source = Path(files.path(image.path))
    failed = failure_path(repo, image_id)
    require_support()
    try:
        data = read_scene(source)
        rotation = rotation_for(data.points, source.suffix.lower(), up_axis)
        header, preview, colours = write_scene(converted_path(repo, image_id), data, rotation)
        write_thumbnail(thumbnail_path(repo, image_id), header.levelled(preview), colours)
    except ValidationFailed as exc:
        reason = exc.context.get("reason")
        _note_failure(failed, f"{exc.detail}: {reason}" if reason else exc.detail)
        raise
    except Exception as exc:
        # A file that reads but does not hold together (faces past its
        # vertices, say), a full disk, too little memory: the same note.
        full = full_disk(exc)
        reason = full.detail if full else f"{type(exc).__name__}: {exc}"
        _note_failure(failed, f"Could not convert this scene: {reason}")
        raise
    finally:
        files.close()
    failed.unlink(missing_ok=True)
    logger.info("Converted %s: %d points, %d faces", source.name, header.points, header.faces)
    return header


def set_up(repo: ProjectRepository, image_id: int, up: SceneUp) -> SceneHeader:
    """Level a converted scene's view on another up, or flip it; only its header changes.

    Its points and boxes stay where they are, in the file's frame.
    """
    path = current_path(repo, image_id)
    header = read_header(path)
    if up == "flip":
        rotation = FLIP @ header.levelling
    else:
        suffix = Path(repo.images.get(image_id).path).suffix.lower()
        rotation = rotation_for(read_positions(path), suffix, up)
    header = replace(header, rotation=tuple(float(v) for v in rotation.ravel()))
    with path.open("r+b") as sink:
        sink.write(header.pack())
    preview, colours = read_preview(path, header)
    write_thumbnail(thumbnail_path(repo, image_id), header.levelled(preview), colours)
    return header


def job_key(repo: ProjectRepository, image_id: int) -> str:
    """One conversion per scene, so the viewer can follow its own."""
    return f"scene:{repo.folder}:{image_id}"


def schedule(jobs: JobBackend, repo: ProjectRepository, image_id: int, up_axis: UpAxis = "auto") -> Job:
    """Convert a scene in the background; a queue worker takes it when there is one."""
    from visiofirm.services.tasks import convert_scene

    payload: dict[str, str | int] = {"project": repo.folder, "image_id": image_id, "up_axis": up_axis}
    failure_path(repo, image_id).unlink(missing_ok=True)
    return jobs.submit(
        "scene",
        job_key(repo, image_id),
        lambda handle: convert_scene(handle, payload),
        payload=payload,
        project=repo.folder,
        # Nobody's right is asked again: the scene is there, and cannot be shown otherwise.
        right=None,
    )
