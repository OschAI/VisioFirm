"""Video probing."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

from visiofirm.domain import VideoRecord
from visiofirm.services.media.cut_short import is_cut_short
from visiofirm.services.media.mp4 import times_in_boxes
from visiofirm.services.media.video_file import stored_times, uneven_times

logger = logging.getLogger(__name__)


def read_video(path: Path) -> tuple[VideoRecord, list[float]] | None:
    """What is stored of a new video, and the seconds of each picture where its rate varies.

    Returns ``None`` when the file cannot be opened.  ``fps`` is then the average one.  Width and height matter:
    video frames are registered as virtual images carrying these dimensions,
    and a zero there makes every frame annotation unscalable.
    """
    import cv2

    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            logger.error("Cannot open video %s", path)
            return None
        fps = capture.get(cv2.CAP_PROP_FPS) or 0.0
        times, counted = uneven_times(str(path))
        # The file's own count can be a guess from its length.
        frame_count = counted or int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if times:
            fps = (counted - 1) / (times[-1] - times[0])
        record = VideoRecord(
            video_id=0,
            path=str(path.resolve()),
            name=path.name,
            duration=frame_count / fps if fps > 0 else 0.0,
            fps=fps,
            frame_count=frame_count,
            width=int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0),
            height=int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0),
        )
        return record, times
    except Exception:
        logger.exception("Error probing %s", path)
        return None
    finally:
        capture.release()


def damage_in(path: Path, video: VideoRecord, times: Sequence[float], begins_at: float | None) -> str | None:
    """What of a new video cannot be shown, as far as that is known without decoding all of it.

    At a constant rate that is its beginning, and what a copy that broke off left out: a damaged frame in
    between says so itself, on the page and in an export. ``begins_at`` is what :func:`first_whole` has of it.
    """
    if begins_at is None:
        return (
            "none of its pictures can be read here: they may show in the browser, but tracking, models and "
            "the frames of an export have none"
        )
    found = [_damaged(path, video, times, begins_at), _missing(path, video)]
    return ". ".join(filter(None, found)) or None


def _damaged(path: Path, video: VideoRecord, times: Sequence[float], begin: float) -> str | None:
    if times:
        stored = stored_times(str(path))
        lost, among = len(stored.times) + stored.lost - len(times), len(stored.times) + stored.lost
        return f"{lost:,} of its {among:,} pictures are damaged and have no frame" if lost > 0 else None
    if not (lost := round(begin * video.fps)):
        return None
    these = "its first picture is" if lost == 1 else f"its first {lost:,} pictures are"
    return f"{these} damaged and cannot be shown. If a browser does not open the video, cut that part off"


def _missing(path: Path, video: VideoRecord) -> str | None:
    if not is_cut_short(path):
        return None
    again = "It may have been copied only in part: add it again from the whole file"
    # Only here is the count one of the pictures that are played, and not a guess from the length.
    boxes = times_in_boxes(str(path))
    whole = sum(seconds >= 0 for seconds in boxes.times) if boxes else 0
    if whole <= video.frame_count:
        return f"the file ends too early, and pictures at its end can be missing. {again}"
    return f"the file ends too early: {video.frame_count:,} of its {whole:,} pictures are there. {again}"
