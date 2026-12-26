"""The address of a video's frame among the images: its video's path or name, ``#`` and the frame's number.

A picture may have a ``#`` too, but its name ends as pictures do: ``scan #1.png`` is no frame.
"""

from __future__ import annotations

import re

_FRAME = re.compile(r"(.+)#\d+", re.DOTALL)


def frame_address(video: str, number: int) -> str:
    return f"{video}#{number}"


def is_frame(address: str) -> bool:
    return _FRAME.fullmatch(address) is not None


def video_of_frame(address: str) -> str:
    """The path or name of a frame's video; "" for what is no frame."""
    found = _FRAME.fullmatch(address)
    return found[1] if found else ""
