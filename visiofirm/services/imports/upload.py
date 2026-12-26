"""An upload's images, videos, 3D scenes and annotations become a project's."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from visiofirm.config import VALID_IMAGE_EXTENSIONS, VALID_SCENE_EXTENSIONS, VALID_VIDEO_EXTENSIONS
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import AnnotationKind, UpAxis
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.projects import ImportResult
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.services import abilities
from visiofirm.services.jobs import JobBackend
from visiofirm.services.media import incoming, placing
from visiofirm.services.scenes import support
from visiofirm.services.uploads import UploadArea


def ingest(
    repo: ProjectRepository,
    upload_id: str,
    user_id: int,
    target_fps: float,
    *,
    up_axis: UpAxis = "auto",
    jobs: JobBackend | None = None,
) -> ImportResult:
    """Move an upload's contents into a project and attach its annotations.

    Archives are unpacked first, so their images and annotation files are
    picked up like any others. Every file that does not make it in is
    reported with the reason, rather than silently dropped. A 3D scene is
    registered at once and converted by a job each, on ``jobs``; without one
    the viewer starts the conversion when the scene is first opened.

    If it fails, what did not get in is in the upload again, to be imported with
    the same id.
    """
    area = UploadArea.open(upload_id, user_id)
    with placing.placing(repo) as placed:
        result = take_in(repo, area, placed, target_fps, up_axis=up_axis, jobs=jobs)
    area.discard()
    return result


def take_in(
    repo: ProjectRepository,
    area: UploadArea,
    placed: placing.Placed,
    target_fps: float,
    *,
    up_axis: UpAxis,
    jobs: JobBackend | None,
) -> ImportResult:
    from visiofirm.services.imports.project import import_annotations
    from visiofirm.services.responses import sidecars
    from visiofirm.services.responses.metadata import apply_upload_metadata

    repo.images_dir.mkdir(parents=True, exist_ok=True)
    rejected: list[RejectedFile] = []
    unread = incoming.unpacked(area.path, rejected)
    if repo.setup_type.is_scene:
        support.require_support(abilities.missing_for_scenes(jobs))
    media = _Media.of(repo)
    media.folder.mkdir(exist_ok=True)  # without its parents: a project deleted by now does not come back

    found = _files(area.path, unread)
    if not found and not rejected:
        raise ValidationFailed("This upload has no files left to import", upload_id=area.upload_id)
    about = [area.path / file for file in found if sidecars.is_meta_file(file)]
    metadata = incoming.sidecars(placed, about, rejected)
    taken = placing.recorded(repo, {media.folder / file.name for file in found})
    for file in found:
        if sidecars.is_meta_file(file) or media.is_annotation(file):
            continue
        target = media.folder / file.name
        if file.suffix.lower() not in media.suffixes:
            reason = f"not a supported {media.kind} format"
            rejected.append(RejectedFile(filename=file.as_posix(), reason=reason))
        elif target in taken or not placed.put(area.path / file, target):
            rejected.append(placing.already_there(file.as_posix()))

    added = incoming.add(repo, placed, rejected, target_fps=target_fps, up_axis=up_axis, jobs=jobs)
    if metadata:
        apply_upload_metadata(repo, metadata)
    annotated = import_annotations(repo, area.path, rejected=rejected)
    return ImportResult(
        new_images=added.images,
        new_videos=added.videos,
        annotated_images=annotated,
        rejected=rejected,
        converting_scenes=added.converting,
        advice=placing.advice(rejected),
    )


def _files(folder: Path, unread: Collection[Path]) -> list[Path]:
    """The upload's files, relative to it, without the hidden ones and the archives that could not be unpacked."""
    found = []
    for item in sorted(folder.rglob("*")):
        file = item.relative_to(folder)
        if item.is_file() and item not in unread and not any(part.startswith(".") for part in file.parts):
            found.append(file)
    return found


@dataclass(frozen=True, slots=True)
class _Media:
    """What a project takes in: files of one kind, into one folder."""

    kind: str
    suffixes: Collection[str]
    folder: Path
    semantic: bool  # its label PNGs are annotations, not images
    # PaddleOCR's recognition crops are assets of its labels, not new images
    # of an OCR project; its det/images copies are the source images themselves.
    ocr: bool

    @classmethod
    def of(cls, repo: ProjectRepository) -> Self:
        tasks = repo.tasks.all()
        semantic = any(task.type.kind is AnnotationKind.MASK for task in tasks)
        ocr = any(task.type_key == "text_region" for task in tasks)
        if repo.setup_type.is_video:
            return cls("video", VALID_VIDEO_EXTENSIONS, repo.videos_dir, semantic, ocr)
        if repo.setup_type.is_scene:
            return cls("3D", VALID_SCENE_EXTENSIONS, repo.images_dir, semantic, ocr)
        return cls("image", {e.lower() for e in VALID_IMAGE_EXTENSIONS}, repo.images_dir, semantic, ocr)

    def is_annotation(self, file: Path) -> bool:
        """Whether this file of an upload, by its place in it, belongs to annotations."""
        from visiofirm.services.imports.files import ANNOTATION_SUFFIXES, is_label_png

        if file.suffix.lower() in ANNOTATION_SUFFIXES or (self.semantic and is_label_png(file)):
            return True
        return self.ocr and any(part.lower() == "rec" for part in file.parts[:-1])
