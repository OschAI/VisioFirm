"""A video's file: the pictures in it, one after another, and the times that are written for them."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from visiofirm.services.media.mp4 import times_in_boxes

if TYPE_CHECKING:
    from cv2 import VideoCapture
    from cv2.typing import MatLike

# How much of a picture's time it may be off an even rate. A frame's time is half of it away from the pictures
# before and after, so it stays on its own one.
_OFF = 0.25
# Pictures a decoder may hold back, to give them out in their order.
_REORDERED = 32
# How many damaged pictures are looked over for one that comes behind them, in one step.
_LOOKED_OVER = 300
# After so many in a row a file is taken to have ended, whatever count it tells: two seconds of trying.
_LOST_AT_MOST = 100_000
# What OpenCV counts from, for a file whose first picture cannot even be read as it is stored.
_BEGIN = 0.0
# The page takes this rate as well for a video that does not tell one.
USUAL_FPS = 30.0


class VideoFile:
    """A video's file as OpenCV reads it, with the time of the picture it is at."""

    def __init__(self, path: str) -> None:
        import cv2

        self._path = path
        self._capture = cv2.VideoCapture(path)
        self.fps = self._capture.get(cv2.CAP_PROP_FPS) or USUAL_FPS
        self._begin: float | None = None
        self._decoded = False
        self.seconds = 0.0
        self.more = self._capture.isOpened()
        self.readable = False
        # Pictures that could not be decoded: since the last that could, and before it.
        self._lost = 0
        self.lost = 0

    @cached_property
    def stored(self) -> StoredTimes:
        return stored_times(self._path)

    def _told(self) -> float:
        return _seconds(self._capture)

    def grab(self) -> bool:
        """Go to the next picture; whether it can be decoded. ``seconds`` are those of the last that could."""
        self.readable = self._capture.grab()
        if not self.readable:
            # OpenCV answers the same for a damaged picture and for the end.
            self._lost += 1
            after = len(self.stored.times) - bisect_right(self.stored.times, self.seconds)
            self.more = self._lost <= after + self.stored.lost + _REORDERED
            return False
        self.lost += self._lost
        self._lost = 0
        told = self._told()
        if self._begin is None:  # pictures before it can be damaged, which a decoder may pass over unsaid
            self._begin = min(told, _begin(self._path)) if told > 0 else told
        if told > 0:
            self.seconds = told - self._begin
        elif self._decoded:  # some files don't tell
            self.seconds += 1 / self.fps
        self._decoded = True
        return True

    def may_have(self, seconds: float) -> bool:
        """Whether a picture shown until then can still come: also behind a damaged part, though not far behind it."""
        reached = self.seconds + max(0, self._lost - _LOOKED_OVER) / self.fps
        return self.more and reached <= seconds

    def seek(self, number: int, before: float) -> bool:
        """Go to about the ``number``-th picture; whether that is one shown ``before`` that time."""
        import cv2

        self._capture.set(cv2.CAP_PROP_POS_FRAMES, number)
        self._lost = 0
        self.more = True
        return self.grab() and self._told() > 0 and self.seconds <= before

    def picture(self) -> MatLike | None:
        read, image = self._capture.retrieve()
        return image if read else None

    def black(self) -> MatLike:
        import cv2
        import numpy as np

        size = (cv2.CAP_PROP_FRAME_HEIGHT, cv2.CAP_PROP_FRAME_WIDTH)
        return np.zeros((*(int(self._capture.get(side)) for side in size), 3), np.uint8)

    def release(self) -> None:
        self._capture.release()


def _seconds(capture: VideoCapture) -> float:
    """What the picture grabbed last tells of its time."""
    import cv2

    return capture.get(cv2.CAP_PROP_POS_MSEC) / 1000


def _begin(path: str) -> float:
    """The second at which the first picture is stored, whether it can be decoded or not."""
    capture = _as_stored(path)
    readable = capture.grab()
    told = [_seconds(capture), *(_seconds(capture) for _ in range(_REORDERED) if capture.grab())]
    capture.release()
    return min(told) if readable else _BEGIN


def _as_stored(path: str) -> VideoCapture:
    """The file, to be read without decoding its pictures."""
    import cv2

    return cv2.VideoCapture(path, cv2.CAP_FFMPEG, [cv2.CAP_PROP_FORMAT, -1])


def first_whole(path: str) -> float | None:
    """When the first picture that can be decoded is shown, counted from the first of all; none without one."""
    file = VideoFile(path)
    while file.more and not file.grab():
        pass
    file.release()
    return file.seconds if file.readable else None


def is_even(times: Sequence[float], fps: float, lost: int = 0) -> bool:
    """Whether every picture is where the rate has it, but for ``lost`` that are missing between them.

    Each is held against its number, so nothing adds up.
    """
    missed = 0
    for number, seconds in enumerate(times):
        off = seconds * fps - number - missed
        if off > _OFF:
            missed += round(off)
            off -= round(off)
        if abs(off) > _OFF or missed > lost:
            return False
    return True


def uneven_times(path: str) -> tuple[list[float], int]:
    """The seconds of each picture of a file, or none where the rate tells them; and how many pictures it has.

    A damaged picture counts where the rate tells its time.
    """
    # The file as it is stored tells enough about most, and is read much faster than it is decoded.
    stored = stored_times(path)
    if stored.are_even:
        return [], len(stored.times) + stored.lost
    file = VideoFile(path)
    times = []
    while file.more:
        if file.grab():
            times.append(round(file.seconds, 6))
    file.release()
    return ([], len(times) + file.lost) if is_even(times, file.fps, file.lost) else (times, len(times))


@dataclass(frozen=True, slots=True)
class StoredTimes:
    """The times written in a file, in order, and how many of its pictures between them are damaged."""

    times: Sequence[float]
    lost: int
    fps: float
    are_even: bool
    # Those of the pictures between a damaged one and the next keyframe: they are decoded from what is not there.
    torn: Sequence[float]

    @property
    def end(self) -> float:
        return (self.times[-1] if self.times else 0) + 1 / self.fps


def stored_times(path: str) -> StoredTimes:
    """Without decoding a picture. A file is read once, until it changes."""
    changed = Path(path).stat()
    return _read_stored_times(path, (changed.st_mtime_ns, changed.st_size))


@lru_cache(maxsize=64)
def _read_stored_times(path: str, _as_of: tuple[int, int]) -> StoredTimes:
    import cv2

    capture = _as_stored(path)
    fps = capture.get(cv2.CAP_PROP_FPS) or USUAL_FPS
    told = capture.get(cv2.CAP_PROP_FRAME_COUNT)
    times: list[float] = []
    lost = failed = 0
    torn: list[float] = []
    is_torn = False
    begin: float | None = None
    # The end looks like a damaged picture: the file's own count, which may be a wrong one, tells how far to look.
    while failed <= max(0, min(told - len(times) - lost, _LOST_AT_MOST)):
        if capture.grab():
            if failed and not times:
                begin = _BEGIN
            times.append(_seconds(capture))
            is_torn = (is_torn or failed > 0) and not capture.get(cv2.CAP_PROP_LRF_HAS_KEY_FRAME)
            if is_torn:
                torn.append(times[-1])
            lost, failed = lost + failed, 0
        else:
            failed += 1
    capture.release()
    if (boxes := times_in_boxes(path)) is not None:
        times = boxes.played(times)
    times.sort()  # they are stored in the order of decoding
    if times:
        begin = times[0] if begin is None else begin
        times = [seconds - begin for seconds in times]
        torn = [seconds - begin for seconds in torn]
    return StoredTimes(times, lost, fps, is_even(times, fps, lost), torn)


def ends_at(path: str, stored: Sequence[float]) -> bool:
    """Whether the last picture is shown when the file has it, which it is not when some before are cut off."""
    file = VideoFile(path)
    file.grab()
    file.seek(max(0, len(stored) - 10), before=stored[-1])
    while file.more:
        file.grab()
    file.release()
    return abs(file.seconds - stored[-1]) < 0.001
