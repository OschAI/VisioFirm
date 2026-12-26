"""The picture of one frame of a video, as a file."""

from __future__ import annotations

from io import BytesIO
from typing import TYPE_CHECKING

from PIL import Image

from visiofirm.errors import ValidationFailed
from visiofirm.services.media.frame_times import Clip, Pictures

if TYPE_CHECKING:
    from cv2.typing import MatLike

DAMAGED = "This frame of the video is damaged"


def jpeg(picture: MatLike) -> bytes:
    """A decoded frame, as OpenCV has it, encoded."""
    import cv2

    encoded = BytesIO()
    Image.fromarray(cv2.cvtColor(picture, cv2.COLOR_BGR2RGB)).save(encoded, format="JPEG", quality=95)
    return encoded.getvalue()


def extract_frame_image(
    clip: Clip, frame_number: int, width: int, height: int, *, torn_too: bool = True
) -> BytesIO:
    """Decode one frame as JPEG bytes. ``frame_number`` is zero-based.

    Without ``torn_too`` a picture that can show parts of others is refused as a damaged one is.
    """
    import cv2

    pictures = Pictures(clip, frame_number)
    if not pictures.opened:
        raise ValidationFailed("Cannot open video")
    try:
        _read, frame = pictures.read()
    finally:
        pictures.release()
    if frame is None or pictures.damaged or (pictures.is_torn and not torn_too):
        why = "Cannot read frame" if frame is None else DAMAGED
        raise ValidationFailed(why, frame=frame_number)

    return BytesIO(jpeg(cv2.resize(frame, (width, height))))
