"""Dataset export API.

    from visiofirm.exporter import VFExporter
    from visiofirm.projects import VFProjects

    proj = VFProjects.get_project('MyProject')
    VFExporter(project=proj, path='/out', format='COCO').export()

Accepts a :class:`~visiofirm.db.repository.ProjectRepository`, its folder, or a
version of a project (:func:`visiofirm.services.versions.snapshots.snapshot`). Everything
below this class reads an :class:`~visiofirm.annotypes.ExportSource`, which both are.

Each task exports through its annotation type's writers, reading only its own
classes and annotations. A project with one task -- every preset -- writes
exactly what it always has; several tasks share one archive, a folder each.
``VISIOFIRM_JSONL`` and ``VISIOFIRM_PARQUET`` write every task into one file.
"""

from __future__ import annotations

import logging
import os
import time
import zipfile
from collections.abc import Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from shutil import copyfileobj
from typing import IO

from visiofirm.annotypes import ExportJob, ExportSource, ProjectTask, export_formats
from visiofirm.annotypes.formats import Writer
from visiofirm.core.filenames import filename_of
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import ValidationFailed
from visiofirm.services.exports.archive import NAMED, discard, exporting, new_archive, note_missing
from visiofirm.services.exports.project_file import project_archive
from visiofirm.services.exports.project_records import image_items, video_items
from visiofirm.services.exports.selection import Selection, select_images
from visiofirm.services.exports.splits import split_images
from visiofirm.services.exports.table import UNIFIED_FORMATS
from visiofirm.services.exports.video_frames import get_videos_and_frames
from visiofirm.services.media import sizes_before
from visiofirm.services.versions.snapshots import Snapshot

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
        selected_images: image paths; omit for the whole project. Of them the archive has the annotated ones
            and those approved or done with nothing on them.
        unannotated: also those that nobody annotated.
        split_choices / split_ratios: dataset splits (image projects only).
        videos: absolute video paths; omit for every annotated video.
        extract_frames: also write decoded frame JPEGs.
        semantic: ``MASK_SEQUENCE`` fills with class id rather than instance
            id; ``MASK_VIDEO`` refuses it, as a lossy codec cannot carry ids.
    """

    def __init__(
        self,
        project: ExportSource | str | Path | None,
        path: str,
        format: str | None = None,
        selected_images: list[str] | None = None,
        split_choices: list[str] | None = None,
        split_ratios: Mapping[str, float] | None = None,
        videos: list[str] | None = None,
        extract_frames: bool = False,
        semantic: bool = False,
        tasks: Mapping[str, str] | None = None,
        unannotated: bool = False,
    ) -> None:
        source = ProjectRepository.open(project) if isinstance(project, str | Path) else project
        # None is what VFProjects.get_project answers for a name it does not know.
        if not isinstance(source, ProjectRepository | Snapshot):
            raise ValidationFailed("Expected a project or its folder", got=type(source).__name__)
        self.repo: ExportSource = source
        info = self.repo.project.info()
        self.project_name = info.name
        self.project_description = info.description
        self.setup_type = info.setup_type
        self.media = info.setup_type.media
        # Dataset versioning snapshots annotations only; video exports from a
        # ref would mix historical labels with the live video state.
        if self.media == "video" and self.repo.is_version():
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
            self.videos = [video.path for video in self.repo.live.videos.annotated()]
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
        self.unannotated = unannotated
        self._selection: Selection | None = None
        self._media: list[str] = []  # names of what the export is of

    def _plan(self, format: str | None, tasks: Mapping[str, str] | None) -> list[tuple[ProjectTask, Writer]]:
        """Each task to export, with its type's writer for the format it is exported as."""
        live = self.repo.tasks.all()
        if tasks:
            chosen = [(self.repo.tasks.named(key), fmt) for key, fmt in tasks.items()]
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
            plan.append((task, exporter.write))
        return plan

    def _selected(self) -> Selection:
        """The images of the export; the writers find out which files are gone."""
        self._selection = select_images(
            self.repo,
            self.format,
            self.selected_images,
            tasks=[task.key for task, _write in self.plan],
            unannotated=self.unannotated,
        )
        if not self._selection.paths:
            raise ValidationFailed("No annotated images to export", project=self.project_name)
        return self._selection

    def _deleted_images(self) -> list[str]:
        """Images of a version that the project no longer has, of those asked for."""
        wanted = {os.path.basename(p) for p in self.selected_images or []}
        found = self.repo.images.deleted()
        return [name for name in found if not wanted or name in wanted]

    def _generate_export(self) -> IO[bytes]:
        """Build the ZIP.

        The splits (or videos) are drawn once, so every task's files cover the same items.
        """
        if self.is_video:
            if self.unified:
                selected = [os.path.basename(path) for path in self.videos]
                records = video_items(self.repo.live, selected)
                return project_archive(self.repo.live, self.format, records)
            videos = get_videos_and_frames(self.repo.live, self.videos)
            self._media = [os.path.basename(chosen.video.path) for chosen in videos]
            job = ExportJob(
                repo=self.repo,
                videos=videos,
                extract_frames=self.extract_frames,
                semantic=self.semantic,
            )
        else:
            assigned = self.repo.images.splits()
            paths = self._selected().paths
            deleted = self._deleted_images()
            self._media = [*map(os.path.basename, paths), *deleted]
            for name in deleted:
                note_missing(name)
            splits = split_images(paths, self.split_choices, self.split_ratios, assigned=assigned)
            if self.unified:
                return project_archive(self.repo, self.format, image_items(self.repo, splits))
            job = ExportJob(repo=self.repo, splits=splits)

        several = len(self.plan) > 1
        part = _with_unannotated if self.unannotated else _narrowed if several else _whole
        written = ((task, write(part(job, self.repo.for_task(task)))) for task, write in self.plan)
        if not several:
            return next(written)[1]
        return _one_archive(written)

    def export(self) -> str:
        """Write the ZIP and return its path; ``missing_files.txt`` in it names files that are gone."""
        suffix = "_video" if self.is_video else ""
        zip_path = self.path / f"{filename_of(self.project_name)}_{self.format}{suffix}.zip"
        if not self.is_video:
            sizes_before.settle(self.repo.live.project_id)
        with exporting(self.path) as files:
            payload = self._generate_export()
            if self._media and files.missing.keys() >= set(self._media):
                raise ValidationFailed(
                    "None of the files to export is on the server or in its storage",
                    project=self.project_name,
                    missing=list(files.missing)[:NAMED],
                )
            held = self._selection.contents(gone=files.missing.keys()) if self._selection else None
            files.save(payload, zip_path, held)

        logger.info(
            "Exported %s (%s) for %s to %s",
            self.format,
            "video" if self.is_video else "image",
            self.project_name,
            zip_path,
        )
        return str(zip_path)


def _whole(job: ExportJob, repo: ExportSource) -> ExportJob:
    """The only task's share of an export: all of it."""
    return replace(job, repo=repo)


def _narrowed(job: ExportJob, repo: ExportSource) -> ExportJob:
    """One of several tasks' share: the images it annotated, and those with nothing on them.

    An image another task labelled is not an empty negative for this one.
    """
    if job.splits is None:
        return replace(job, repo=repo)
    own = _looked_at(repo)
    splits = {name: [path for path in paths if path in own] for name, paths in job.splits.items()}
    return replace(job, repo=repo, splits=splits)


def _with_unannotated(job: ExportJob, repo: ExportSource) -> ExportJob:
    """A task's share where images that nobody annotated were asked for: all, and which of them those are."""
    paths = {path for of_split in (job.splits or {}).values() for path in of_split}
    return replace(job, repo=repo, unannotated=frozenset(paths - _looked_at(repo)))


def _looked_at(repo: ExportSource) -> set[str]:
    return {record.path for record in (*repo.images.annotated(), *repo.images.finished_empty())}


def _one_archive(parts: Iterable[tuple[ProjectTask, IO[bytes]]]) -> IO[bytes]:
    """Each task's archive as a folder named by its key, in one archive."""
    buffer = new_archive()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as combined:
        for task, part in parts:
            with zipfile.ZipFile(part) as archive:
                for member in archive.infolist():
                    into = zipfile.ZipInfo(f"{task.key}/{member.filename}", time.localtime()[:6])
                    into.compress_type, into.file_size = zipfile.ZIP_DEFLATED, member.file_size
                    with archive.open(member) as source, combined.open(into, "w") as sink:
                        copyfileobj(source, sink)
            discard(part)
    buffer.seek(0)
    return buffer
