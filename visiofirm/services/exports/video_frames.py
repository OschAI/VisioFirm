"""The videos of an export and their annotated frames, and the pictures of those frames.

There are no splits: all annotated frames of the selected videos form a single set.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING
from zipfile import ZipFile

from pydantic import JsonValue

from visiofirm.annotypes import ExportJob, ExportSource
from visiofirm.core.fields import ClassSchema, load_values
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, FrameRecord, VideoRecord
from visiofirm.errors import ValidationFailed
from visiofirm.services.exports.archive import export_file, note_missing
from visiofirm.services.media.frame_image import extract_frame_image
from visiofirm.services.media.frame_times import Clip, FrameTimes
from visiofirm.services.media.frames_in_file import frames_in_file, join_same_pictures
from visiofirm.services.versions.tasks import with_labels

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class VideoExport:
    """A video and the frames of it that carry annotations, numbered as their pictures are in the file."""

    video: VideoRecord
    frames: tuple[FrameRecord, ...]
    places: tuple[int, ...]  # of the frames to annotate and the annotated ones, in their order
    times: FrameTimes
    same_picture: dict[int, int]  # image ids: of a frame left out, and of the later one with its picture
    without_picture: frozenset[int]

    @property
    def name(self) -> str:
        return self.video.name

    @property
    def size(self) -> tuple[int, int]:
        return self.video.width, self.video.height

    def frame_name(self, frame: FrameRecord) -> str:
        return f"{self.name}_{frame.frame_number:06d}"


@dataclass(frozen=True, slots=True)
class VideoContents:
    """What a writer of videos gets. ``shape`` is the exported task's annotation type."""

    repo: ExportSource
    shape: str
    videos: Sequence[VideoExport]
    annotations: dict[int, list[Annotation]]
    extract_frames: bool
    semantic: bool

    def read_schemas(self) -> dict[str, ClassSchema]:
        """The classes in their order, none missing for the annotations."""
        return with_labels(
            self.repo.classes.schemas(), (a.label for held in self.annotations.values() for a in held)
        )

    def of(self, frame: FrameRecord) -> list[Annotation]:
        return self.annotations.get(frame.image_id, [])

    def track_values(self, export: VideoExport) -> dict[int, dict[str, JsonValue]]:
        """Per-track attribute values of a video, by track id."""
        tracks = self.repo.live.tracks.of_video(export.video.video_id)
        return {track.track_id: load_values(track.attributes) for track in tracks}

    def add_frame(self, archive: ZipFile, export: VideoExport, frame: FrameRecord) -> bool:
        """Put the frame's picture into the archive if they are wanted; whether it is there."""
        return self.extract_frames and _add_frame(archive, export, frame)


def read_videos(job: ExportJob) -> VideoContents:
    """The annotations of every selected frame, in one query for all the videos."""
    videos = job.videos or ()
    held = job.repo.annotations.by_image(
        [i for video in videos for i in (*(f.image_id for f in video.frames), *video.same_picture)]
    )
    for video in videos:
        join_same_pictures(video.name, held, video.same_picture)
    shape = job.repo.tasks.current().type_key
    return VideoContents(job.repo, shape, videos, held, job.extract_frames, job.semantic)


def chosen_videos(videos: Sequence[VideoRecord], selected: Collection[str]) -> list[VideoRecord]:
    """Those selected by filename, as the editor sends them, or by path on the server; all when none is."""
    wanted = {*selected, *(str(Path(path).resolve()) for path in selected)}
    return [
        video
        for video in videos
        if not wanted or Path(video.path).name in wanted or str(Path(video.path).resolve()) in wanted
    ]


def get_videos_and_frames(
    repo: ProjectRepository, selected_videos: Collection[str] = ()
) -> list[VideoExport]:
    """Collect annotated frames for the selected videos (all when omitted)."""
    videos = chosen_videos(repo.videos.all(), selected_videos) if selected_videos else repo.videos.annotated()
    exports = []
    for video in videos:
        frames = repo.videos.annotated_frames(video.video_id)
        if not frames:
            logger.warning("No annotated frames for video %s", video.name)
            continue
        exports.append(_numbered(repo, video, frames))

    if not exports:
        raise ValidationFailed("No annotated videos found")

    logger.info(
        "Exporting %d videos with %d annotated frames", len(exports), sum(len(e.frames) for e in exports)
    )
    return exports


def _numbered(repo: ProjectRepository, video: VideoRecord, frames: Sequence[FrameRecord]) -> VideoExport:
    found = frames_in_file(repo, video, [frame.frame_number for frame in frames])
    images = {frame.frame_number: frame.image_id for frame in frames}
    asked = [frame.frame_number for frame in repo.videos.frames(video.video_id) if frame.subsampled]
    return VideoExport(
        video=replace(video, frame_count=found.frame_count),
        frames=tuple(
            replace(frame, frame_number=found.place(frame.frame_number))
            for frame in frames
            if frame.frame_number not in found.same_picture
        ),
        places=tuple(sorted({found.place(number) for number in (*asked, *images)})),
        times=found.in_file,
        same_picture={images[earlier]: images[later] for earlier, later in found.same_picture.items()},
        without_picture=frozenset(map(found.place, found.without_picture)),
    )


def _add_frame(archive: ZipFile, export: VideoExport, frame: FrameRecord) -> bool:
    if frame.frame_number in export.without_picture:  # each look for one would go through the damaged part
        return False
    path = export_file(export.video.path)
    if path is None:
        return False
    member = f"frames/{export.frame_name(frame)}.jpg"
    try:
        picture = extract_frame_image(Clip(path, export.times), frame.frame_number, *export.size)
    except ValidationFailed as exc:
        logger.error("Frame %s of %s: %s", frame.frame_number, export.name, exc.detail)
        note_missing(f"{member}: {exc.detail}")
        return False
    archive.writestr(member, picture.getvalue())
    return True


def add_videos(archive: ZipFile, videos: Sequence[VideoExport]) -> None:
    """Include the source videos under ``videos/``."""
    for export in videos:
        if path := export_file(export.video.path):
            archive.write(path, f"videos/{export.name}")
