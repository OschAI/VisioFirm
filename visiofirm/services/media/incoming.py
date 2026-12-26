"""Recording the files of an upload that has just been put in a project's folder."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import JsonValue

from visiofirm.core.fields import json_fault
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import UpAxis
from visiofirm.schemas.uploads import RejectedFile
from visiofirm.services.imports.archive import BROKEN, fault_in, unpack_archive
from visiofirm.services.imports.files import ARCHIVE_SUFFIXES
from visiofirm.services.imports.pictures import measure
from visiofirm.services.jobs import JobBackend
from visiofirm.services.media import placing
from visiofirm.services.media.journal import Line
from visiofirm.services.media.probing import damage_in, read_video
from visiofirm.services.media.video_file import first_whole
from visiofirm.services.responses.sidecars import parse_metadata_file
from visiofirm.services.scenes import converting

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class Added:
    images: int = 0
    videos: int = 0
    converting: int = 0


def unpacked(folder: Path, rejected: list[RejectedFile]) -> set[Path]:
    """Unpack the archives of an upload where they are; those that cannot be read."""
    unread: set[Path] = set()
    for archive in sorted(folder.iterdir()):
        if archive.is_file() and archive.suffix.lower() in ARCHIVE_SUFFIXES:
            try:
                refused = unpack_archive(archive)
            except BROKEN as exc:
                rejected.append(RejectedFile(filename=archive.name, reason=fault_in(exc)))
                unread.add(archive)
                continue
            rejected.extend(
                RejectedFile(filename=f"{archive.name}: {name}", reason="not a path inside the archive")
                for name in refused
            )
    return unread


def sidecars(
    placed: placing.Placed, files: Sequence[Path], rejected: list[RejectedFile]
) -> dict[str, dict[str, JsonValue]]:
    """The metadata of an upload's items by name; its files are set aside, as they are no annotations.

    To be read before any media is moved: a malformed one rejects the upload.
    """
    metadata: dict[str, dict[str, JsonValue]] = {}
    for file in files:
        for name, meta in parse_metadata_file(file).items():
            faults = {key: fault for key, value in meta.items() if (fault := json_fault([key, value]))}
            metadata[name] = {key: value for key, value in meta.items() if key not in faults}
            rejected.extend(
                RejectedFile(filename=file.name, reason=f"left out {key!r} of {name!r}: it {fault}")
                for key, fault in faults.items()
            )
    for file in files:
        placed.set_aside(file)
    return metadata


def add(
    repo: ProjectRepository,
    placed: placing.Placed,
    rejected: list[RejectedFile],
    *,
    target_fps: float,
    up_axis: UpAxis,
    jobs: JobBackend | None,
) -> Added:
    """Add them as what the project is made of; those that cannot be are named in ``rejected``."""
    if repo.setup_type.is_scene:
        return _add_scenes(repo, placed, rejected, up_axis, jobs)
    if repo.setup_type.is_video:
        return Added(
            videos=sum(_add_video(repo, placed, path, rejected, target_fps) for path in placed.origins)
        )
    add_pictures(repo, placed, rejected)
    return Added(images=len(placed.paths))


def add_pictures(repo: ProjectRepository, placed: placing.Placed, rejected: list[RejectedFile]) -> None:
    """Add the files that can be read as images."""
    measured = measure(list(placed.origins))
    for path, reason in measured.refused.items():
        _reject(rejected, placed, path, reason)
    lost = placing.add_images(repo, placed, measured.images)
    rejected.extend(placing.already_there(name) for name in lost)


def _reject(rejected: list[RejectedFile], placed: placing.Placed, path: Path, reason: str) -> None:
    rejected.append(RejectedFile(filename=path.name, reason=reason))
    placed.refused.add(path)


def _add_scenes(
    repo: ProjectRepository,
    placed: placing.Placed,
    rejected: list[RejectedFile],
    up_axis: UpAxis,
    jobs: JobBackend | None,
) -> Added:
    # Read in the background: a lidar sweep can take longer to read than
    # a request may last. Size comes from the file, so none is recorded.
    entries = [(str(path.resolve()), 0, 0) for path in placed.origins]
    try:
        lost = placing.add_images(repo, placed, entries)
        rejected.extend(placing.already_there(name) for name in lost)
    finally:  # those that are in are converted, also when the storage failed at a later one
        if jobs is not None and placed.paths:
            added = repo.images.by_path()
            for path in sorted(placed.paths):
                converting.schedule(jobs, repo, added[path].image_id, up_axis)
    return Added(images=len(placed.paths), converting=len(placed.paths) if jobs is not None else 0)


def _add_video(
    repo: ProjectRepository,
    placed: placing.Placed,
    path: Path,
    rejected: list[RejectedFile],
    target_fps: float,
) -> bool:
    read = read_video(path)
    if read is None:
        logger.warning("Could not read video metadata for %s", path.name)
        _reject(rejected, placed, path, "not a readable video")
        return False
    begins_at = first_whole(str(path))
    damage = damage_in(path, *read, begins_at)
    placed.journal.note(Line(target_fps=target_fps))
    video_id = placing.add_video(repo, placed, *read, begins_at)
    if video_id is None:
        rejected.append(placing.already_there(path.name))
        placed.refused.add(path)
        return False
    repo.videos.register_frames(video_id, target_fps=target_fps)
    if damage:
        rejected.append(RejectedFile(filename=path.name, reason=damage))
    return True
