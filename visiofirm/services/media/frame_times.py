"""When each frame of a video is shown, and reading the picture that is shown then.

A frame is a number that annotations are kept under, and it is one picture of the video, the same on the page and
here. :class:`FrameTimes` tells which, and it alone knows that there are two kinds of videos:

* Most show their pictures at one rate, and frame ``n`` is in the middle of the ``n``-th interval. So it is also
  in those whose rate varies, as many of phones do, that came in before their times were stored: what people drew
  on them was drawn on the picture shown then, which need not be the ``n``-th.
* The others have the times of their pictures stored (``video.frame_times``), and frame ``n`` is the ``n``-th.

Where the pictures are in the file is something else, and changes no frame: ``video.picture_times`` keeps it. That
of a new video is measured when it is added, that of one from before when an export or an import first needs it,
or when the page opens it if it need not be decoded for that. So does ``video.begins_at`` when the first picture
is that is not damaged: the page has to know, and opening a video fetches nothing from an object storage for it.

The page is given a time to go to, where the rate varies one near the beginning of the picture: Chromium shows
the next picture well before a long one ends, if a keyframe follows it.

OpenCV's own seek goes by the rate alone and lands beside the frame where that varies.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from math import ceil
from pathlib import Path
from typing import TYPE_CHECKING

from visiofirm.db.records import VideoTimes
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import VideoRecord
from visiofirm.errors import VisioFirmError
from visiofirm.services.media import video_file
from visiofirm.storage import local_path

if TYPE_CHECKING:
    from cv2.typing import MatLike

# How far into a picture the page goes where the rate varies, in seconds.
_INTO = 0.02


@dataclass(frozen=True, slots=True)
class FrameTimes:
    """The seconds of a video's frames, counted from its first picture."""

    fps: float
    of_pictures: Sequence[float] = ()

    def start(self, number: int) -> float:
        past = number - len(self.of_pictures)
        if past < 0:
            return self.of_pictures[number]
        return (self.of_pictures[-1] + (past + 1) / self.fps) if self.of_pictures else number / self.fps

    def middle(self, number: int) -> float:
        """The time that decides which picture is the frame's: the one shown then, away from both its ends."""
        return (self.start(number) + self.start(number + 1)) / 2

    def seek_to(self, number: int, in_file: FrameTimes) -> float:
        """Where the page goes for that picture; several frames can have the same one."""
        if not in_file.of_pictures:
            return self.middle(number)
        place = self.place(number, in_file)
        begin = in_file.start(place)
        return begin + min((in_file.start(place + 1) - begin) / 2, _INTO)

    def place(self, number: int, in_file: FrameTimes) -> int:
        """Which picture of the file is the frame's, as other programs count them: from 0."""
        return number if in_file is self else bisect_right(in_file.of_pictures, self.middle(number)) - 1

    def frame_at(self, place: int, in_file: FrameTimes) -> int:
        """The first frame that shows the file's picture at ``place``, or the next picture if none does."""
        return place if in_file is self else max(0, ceil(in_file.start(place) * self.fps - 0.5))


def frame_times(repo: ProjectRepository, video: VideoRecord) -> FrameTimes:
    return kept_times(repo, video)[0]


def kept_times(repo: ProjectRepository, video: VideoRecord) -> tuple[FrameTimes, FrameTimes | None]:
    """The times of a video's frames, and those of the pictures in its file: None if they were never measured."""
    return _as_kept(video, repo.videos.times(video.video_id))


def _as_kept(video: VideoRecord, kept: VideoTimes) -> tuple[FrameTimes, FrameTimes | None]:
    times = FrameTimes(video.fps or video_file.USUAL_FPS, kept.of_frames)
    if kept.of_pictures is None:
        return times, None
    return times, times if kept.of_frames else _in_file(times, kept.of_pictures)


def _in_file(times: FrameTimes, pictures: Sequence[float]) -> FrameTimes:
    return FrameTimes(times.fps, pictures) if pictures else times


@dataclass(frozen=True, slots=True)
class Clip:
    """A video's file, and the times of its frames."""

    path: str
    times: FrameTimes


def clip_of(repo: ProjectRepository, video: VideoRecord) -> Clip:
    return Clip(local_path(video.path), frame_times(repo, video))


def measured_times(repo: ProjectRepository, video: VideoRecord, clip: Clip) -> FrameTimes:
    """The times of the pictures in the file, measured now, and kept for the next time."""
    pictures = video_file.uneven_times(clip.path)[0]
    repo.videos.keep_picture_times(video.video_id, pictures)
    return _in_file(clip.times, pictures)


@dataclass(frozen=True, slots=True)
class PageTimes:
    """By what the page finds a video's frames."""

    times: FrameTimes
    in_file: FrameTimes
    # A browser would count the frames from the first picture that it can show.
    beginning_is_damaged: bool


def page_times(repo: ProjectRepository, video: VideoRecord) -> PageTimes:
    """What is kept, without the file. What was never measured is measured now, and kept."""
    kept = repo.videos.times(video.video_id)
    times, in_file = _as_kept(video, kept)
    begins_at = kept.begins_at
    if (in_file is None or begins_at is None) and (file := _file_of(video)):
        if in_file is None:
            pictures, are_measured = _times_of_pictures(*file)
            in_file = _in_file(times, pictures)
            if are_measured:
                repo.videos.keep_picture_times(video.video_id, pictures)
        if begins_at is None:
            begins_at = video_file.first_whole(file[0]) or 0.0
            repo.videos.keep_beginning(video.video_id, begins_at)
    # Without its file nothing is shown.
    return PageTimes(times, in_file or times, (begins_at or 0.0) > 0.001)


def _file_of(video: VideoRecord) -> tuple[str, tuple[int, int]] | None:
    """Where a video's file is, and what tells whether it changed; None without one."""
    try:
        path = local_path(video.path)
        changed = Path(path).stat()
    except (OSError, VisioFirmError):
        return None
    return path, (changed.st_mtime_ns, changed.st_size)


@lru_cache(maxsize=64)
def _times_of_pictures(path: str, _as_of: tuple[int, int]) -> tuple[tuple[float, ...], bool]:
    """As :func:`video_file.uneven_times` has them, but decoded only if need be: somebody waits for the video to open.

    Also whether they are measured: the times that are stored in a file are those of damaged pictures too.
    """
    stored = video_file.stored_times(path)
    if stored.are_even:
        return (), True
    if video_file.ends_at(path, stored.times):
        return tuple(stored.times), False
    return tuple(video_file.uneven_times(path)[0]), True


class Pictures:
    """The pictures of a video's frames, one after another from frame ``first``.

    ``damaged`` tells of the frame read last that its own picture cannot be decoded: it has the one before,
    or a black one at the beginning.
    """

    def __init__(self, clip: Clip, first: int = 0) -> None:
        self._clip = clip
        self._number = first
        self._image: MatLike | None = None
        self._shown = 0.0
        self.damaged = False
        self._open()
        self.opened = self._file.readable
        if self.opened:
            self._go_before(clip.times.middle(first))

    def _open(self) -> None:
        self._file = video_file.VideoFile(self._clip.path)
        while self._file.more and not self._file.grab():
            pass

    def _go_before(self, seconds: float) -> None:
        wanted = int(seconds * self._file.fps)
        back = 5
        while (near := wanted - back) > 0:
            if self._file.seek(near, before=seconds):
                return
            back *= 10  # it landed too late, or in a damaged part
        if back > 5:
            self.release()
            self._open()

    def read(self) -> tuple[bool, MatLike | None]:
        """The next frame's picture; none once the video has ended. Two frames can have the same one."""
        seconds = self._clip.times.middle(self._number)
        self._number += 1
        while self._file.may_have(seconds):
            if self._file.readable:
                self._image, self._shown = self._file.picture(), self._file.seconds
            self._file.grab()
        self.damaged = False
        if self._image is None and self._file.more and not self._file.stored.are_even:
            self.damaged = True
        # At a rate that varies a picture may be shown for long, and be that of many frames.
        if seconds >= self.shown_until and self._file.stored.are_even:
            if seconds >= self.stored_until:
                return False, None
            self.damaged = True
        if self.damaged and self._image is None:
            return True, self._file.black()
        return self._image is not None, self._image

    @property
    def shown_until(self) -> float:
        """When the picture of the frame read last ends at the video's rate."""
        return 0.0 if self._image is None else self._shown + 1 / self._file.fps

    @property
    def is_torn(self) -> bool:
        """Whether that picture can show parts of others: it comes behind a damaged one, before the next keyframe."""
        return any(abs(seconds - self._shown) < 0.001 for seconds in self._file.stored.torn)

    @property
    def stored_until(self) -> float:
        return self._file.stored.end

    def release(self) -> None:
        self._file.release()
