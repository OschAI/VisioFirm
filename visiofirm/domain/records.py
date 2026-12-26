"""A project's items: images, videos, their frames and tracks."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ImageRecord:
    image_id: int
    path: str
    width: int
    height: int

    @property
    def size(self) -> tuple[int, int]:
        return (self.width, self.height)


@dataclass(frozen=True, slots=True)
class VideoRecord:
    video_id: int
    path: str
    name: str
    duration: float
    fps: float
    frame_count: int
    width: int
    height: int

    def timestamp_of(self, frame_number: int) -> float:
        return frame_number / self.fps if self.fps > 0 else 0.0


@dataclass(frozen=True, slots=True)
class FrameRecord:
    frame_id: int
    video_id: int
    image_id: int
    frame_number: int
    subsampled: bool
    timestamp: float


@dataclass(frozen=True, slots=True)
class VideoTrack:
    """One object's identity across a video's frames.

    Per-track attribute values live here; per-frame ones live on each frame's
    annotation rows. ``attributes`` is canonical JSON, None when none are set.
    """

    track_id: int
    video_id: int
    label: str
    attributes: str | None = None
    created_by: int | None = None
    created_at: str = ""
