"""A video's frames for a tracker, with the job's progress and its end on the way."""

from __future__ import annotations

import logging
from collections.abc import Generator

import numpy as np

from visiofirm.core.arrays import Bytes
from visiofirm.errors import NotFound
from visiofirm.services.jobs import JobHandle
from visiofirm.services.media.frame_times import Clip, Pictures

logger = logging.getLogger(__name__)


def opened(clip: Clip, first: int) -> Pictures:
    """The video's pictures from frame ``first`` on."""
    pictures = Pictures(clip, first)
    if not pictures.opened:
        raise NotFound("Failed to open video", path=clip.path)
    return pictures


def frames_of(
    clip: Clip, first: int, last: int, handle: JobHandle | None
) -> Generator[tuple[int, Bytes], None, None]:
    """Frames ``first`` to ``last``, numbered, as OpenCV reads them; fewer where the video ends before."""
    pictures = opened(clip, first)
    try:
        for n in range(first, last + 1):
            if handle is not None:
                _step(handle, n, first, last)
            _, image = pictures.read()
            if image is None:
                logger.warning("Video ended at frame %d of %s", n, clip.path)
                if handle is not None:
                    handle.progress(100, f"The video ended at frame {n} of {last}")
                return
            yield n, image.astype(np.uint8, copy=False)
    finally:
        pictures.release()


def _step(handle: JobHandle, n: int, first: int, last: int) -> None:
    """Report progress for frame ``n`` and stop if the job was cancelled."""
    handle.raise_if_cancelled()
    handle.progress(
        100 * (n - first) / max(1, last - first),
        f"frame {n} of {last}",
        done=n - first,
        total=last - first,
        items="frames",
    )
