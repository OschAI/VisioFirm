"""Video probing."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def get_video_metadata(video_path: str) -> dict[str, float | int] | None:
    """Read fps, frame count, duration and frame size.

    Returns ``None`` when the file cannot be opened.  Width and height matter:
    video frames are registered as virtual images carrying these dimensions,
    and a zero there makes every frame annotation unscalable.
    """
    import cv2

    capture = cv2.VideoCapture(video_path)
    try:
        if not capture.isOpened():
            logger.error("Cannot open video %s", video_path)
            return None
        fps = capture.get(cv2.CAP_PROP_FPS) or 0.0
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        return {
            "fps": fps,
            "frame_count": frame_count,
            "duration": frame_count / fps if fps > 0 else 0.0,
            "width": int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0),
            "height": int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0),
        }
    except Exception as exc:  # noqa: BLE001
        logger.error("Error probing %s: %s", video_path, exc)
        return None
    finally:
        capture.release()
