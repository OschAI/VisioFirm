"""Dataset export API.

    from visiofirm.exporter import VFExporter
    from visiofirm.projects import VFProjects

    proj = VFProjects.get_project('MyProject')
    VFExporter(project=proj, path='/out', format='COCO').export()

Accepts either a :class:`~visiofirm.db.repository.ProjectRepository` or any
object exposing its ``root`` folder, and resolves both to a
repository.  Everything below this class reads through that repository rather
than the pre-1.4 table names.

Each task exports through its annotation type's writers, reading only its own
classes and annotations. A project with one task -- every preset -- writes
exactly what it always has; several tasks share one archive, a folder each.
``VISIOFIRM_JSONL`` and ``VISIOFIRM_PARQUET`` write every task into one file.
"""

from __future__ import annotations

import logging
import os
import zipfile
from collections.abc import Mapping
from dataclasses import replace
from io import BytesIO
from pathlib import Path

from visiofirm.annotypes import ExportJob, TaskExporter, export_formats
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import ProjectTask
from visiofirm.errors import ValidationFailed
from visiofirm.utils.export_unified import (
    UNIFIED_FORMATS,
    generate_unified_export,
    generate_unified_video_export,
)
from visiofirm.utils.export_utils import split_images
from visiofirm.utils.video_export_utils import get_videos_and_frames

logger = logging.getLogger(__name__)


class VFExporter:
    """Export a project's annotations to a ZIP in one of several formats.

    Args:
        project: project or repository to export.
        path: directory the ZIP is written into.
        format: every task's format: image (``COCO``, ``YOLO``, ``PASCAL_VOC``,
            ``CSV``, ``MASK``, ``KITTI_3D``, ``NUSCENES``) or video
            (``COCO_VIDEO``, ``MOT``, ``COCO_SEG_VIDEO``, ``MASK_SEQUENCE``,
            ``MASK_VIDEO``), as the task's type allows; or ``VISIOFIRM_JSONL``
            or ``VISIOFIRM_PARQUET`` for every task in one file.
        tasks: task key to format, to export only those tasks, each its own way.
        selected_images: absolute image paths; omit for every annotated image.
        split_choices / split_ratios: dataset splits (image projects only).
        videos: absolute video paths; omit for every annotated video.
        extract_frames: also write decoded frame JPEGs.
        semantic: ``MASK_SEQUENCE`` fills with class id rather than instance
            id; ``MASK_VIDEO`` refuses it, as a lossy codec cannot carry ids.
    """

    def __init__(
        self,
        project: ProjectRepository | str | Path,
        path: str,
        format: str | None = None,
        selected_images: list[str] | None = None,
        split_choices: list[str] | None = None,
        split_ratios: dict[str, int] | None = None,
        videos: list[str] | None = None,
        extract_frames: bool = False,
        semantic: bool = False,
        tasks: Mapping[str, str] | None = None,
    ) -> None:
        self.repo = ProjectRepository.of(project)
        info = self.repo.info()
        self.project_name = info.name
        self.project_description = info.description
        self.setup_type = info.setup_type
        self.media = info.setup_type.media
        # Dataset versioning snapshots annotations only; video exports from a
        # ref would mix historical labels with the live video state.
        if self.media == "video" and self.repo.__class__.__name__ == "SnapshotRepository":
            raise ValidationFailed(
                "Versioned exports are not supported for video projects", project=self.project_name
            )
        self.videos = list(videos or [])
        self.is_video = self.media == "video"

        if format is None and not tasks:
            raise ValidationFailed("Name an export format, or a format per task")
        self.format = format or "-".join(sorted(set((tasks or {}).values())))
        self.unified = format in UNIFIED_FORMATS
        if self.unified and tasks:
            raise ValidationFailed(f"{format} carries every task: leave the tasks out")
        self.plan = [] if self.unified else self._plan(format, tasks)

        # Video projects export every annotated video when none is named.
        if self.is_video and not self.videos and not self.unified:
            self.videos = [video.path for video in self.repo.videos_with_annotations()]
            if not self.videos:
                raise ValidationFailed("No annotated videos in this project", project=self.project_name)

        destination = Path(path)
        if destination.is_file() or str(destination) == os.sep:
            raise ValidationFailed("path must be a directory", path=str(destination))

        self.path = destination
        self.selected_images = selected_images
        self.split_choices = split_choices or ["train"]
        self.split_ratios = split_ratios or {"train": 100}
        self.extract_frames = extract_frames
        self.semantic = semantic

    def _plan(
        self, format: str | None, tasks: Mapping[str, str] | None
    ) -> list[tuple[ProjectTask, TaskExporter]]:
        """Each task to export, with its type's writer for the format it is exported as."""
        live = self.repo.tasks()
        if tasks:
            chosen = [(self.repo.task_named(key), fmt) for key, fmt in tasks.items()]
        else:
            chosen = [(task, format or "") for task in live]
        if not chosen:
            raise ValidationFailed("This project has no task to export", project=self.project_name)
        plan = []
        for task, fmt in chosen:
            kind = task.type
            exporter = kind.exporters.get(fmt)
            if exporter is None or self.media not in exporter.media:
                supported = export_formats(kind, self.media)
                subject = f"{task.name} tasks" if len(live) > 1 else f"{self.setup_type.value} projects"
                raise ValidationFailed(
                    f"{subject} cannot export as {fmt}", supported=supported, task=task.key
                )
            plan.append((task, exporter))
        return plan

    def _unified_images(self) -> list[str]:
        """Annotated images; when the project carries fields, columns, metadata or
        responses, every project image so item-only answers are exported too.
        A versioned export (a commit/tag ref) covers only the images annotated
        at that ref: item responses, fields and metadata are not versioned."""
        from sqlalchemy import select

        from visiofirm.db.engine import connection
        from visiofirm.db.tables import image, item_response, project_column
        from visiofirm.schema.store import stored_document_fields

        if self.repo.__class__.__name__ == "SnapshotRepository":
            return self._annotated_images()
        with connection() as conn:
            fields, _weights = stored_document_fields(conn, self.repo.project_id)
            has_columns = conn.execute(
                select(project_column.c.id)
                .where(project_column.c.project_id == self.repo.project_id)
                .limit(1)
            ).first()
            has_meta = conn.execute(
                select(image.c.id)
                .where(image.c.project_id == self.repo.project_id, image.c.meta.is_not(None))
                .limit(1)
            ).first()
            has_responses = conn.execute(
                select(item_response.c.id)
                .join(image, image.c.id == item_response.c.image_id)
                .where(image.c.project_id == self.repo.project_id)
                .limit(1)
            ).first()
            if not (fields or has_columns or has_meta or has_responses):
                return self._annotated_images()
            paths = [
                row["path"]
                for row in conn.execute(
                    select(image.c.id, image.c.path)
                    .where(image.c.project_id == self.repo.project_id)
                    .order_by(image.c.id)
                ).mappings()
            ]
        if self.selected_images:
            wanted = {os.path.basename(item) for item in self.selected_images}
            paths = [path for path in paths if os.path.basename(path) in wanted]
        present = [path for path in paths if os.path.exists(path)]
        if not present:
            raise ValidationFailed("No annotated images to export", project=self.project_name)
        return present

    def _annotated_images(self) -> list[str]:
        """Absolute paths of annotated images that still exist on disk."""
        paths = [image.path for image in self.repo.annotated_images()]

        if self.selected_images:
            wanted = {os.path.basename(p) for p in self.selected_images}
            paths = [p for p in paths if os.path.basename(p) in wanted]

        present = [p for p in paths if os.path.exists(p)]
        if len(present) != len(paths):
            logger.warning("Skipping %d annotated image(s) missing from disk", len(paths) - len(present))
        if not present:
            raise ValidationFailed("No annotated images to export", project=self.project_name)
        return present

    def _generate_export(self) -> BytesIO:
        """Build the ZIP in memory.

        The splits (or videos) are drawn once, so every task's files cover the same items.
        """
        if self.is_video:
            if self.unified:
                selected = [os.path.basename(path) for path in self.videos] if self.videos else None
                return generate_unified_video_export(self.repo, self.format, selected)
            job = ExportJob(
                repo=self.repo,
                videos=get_videos_and_frames(self.repo, self.videos),
                extract_frames=self.extract_frames,
                semantic=self.semantic,
            )
        else:
            assigned = self.repo.image_splits()
            if self.unified:
                splits = split_images(
                    self._unified_images(), self.split_choices, self.split_ratios, assigned=assigned
                )
                return generate_unified_export(self.repo, splits, self.format)
            splits = split_images(
                self._annotated_images(), self.split_choices, self.split_ratios, assigned=assigned
            )
            job = ExportJob(repo=self.repo, splits=splits)

        several = len(self.plan) > 1
        written = [
            (task, exporter.write(_part(job, self.repo.for_task(task), narrow=several)))
            for task, exporter in self.plan
        ]
        if not several:
            return written[0][1]
        return _one_archive(written)

    def export(self) -> str:
        """Write the ZIP and return its path."""
        self.path.mkdir(parents=True, exist_ok=True)
        payload = self._generate_export()

        suffix = "_video" if self.is_video else ""
        zip_path = self.path / f"{self.project_name}_{self.format}{suffix}.zip"
        zip_path.write_bytes(payload.getvalue())

        logger.info(
            "Exported %s (%s) for %s to %s",
            self.format,
            "video" if self.is_video else "image",
            self.project_name,
            zip_path,
        )
        return str(zip_path)


def _part(job: ExportJob, repo: ProjectRepository, *, narrow: bool) -> ExportJob:
    """One task's share of the export; ``narrow`` keeps only the images it annotated.

    An image another task labelled is not an empty negative for this one.
    """
    if not narrow or job.splits is None:
        return replace(job, repo=repo)
    own = {record.path for record in repo.annotated_images()}
    splits = {name: [path for path in paths if path in own] for name, paths in job.splits.items()}
    return replace(job, repo=repo, splits=splits)


def _one_archive(parts: list[tuple[ProjectTask, BytesIO]]) -> BytesIO:
    """Each task's archive as a folder named by its key, in one archive."""
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as combined:
        for task, part in parts:
            with zipfile.ZipFile(part) as archive:
                for member in archive.infolist():
                    combined.writestr(f"{task.key}/{member.filename}", archive.read(member))
    buffer.seek(0)
    return buffer
