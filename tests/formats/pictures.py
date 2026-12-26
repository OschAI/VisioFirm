"""Pictures that show where they were cut from, and the names their files have."""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

_STEP = 7  # what a pixel's red says per column, and its green per row


@dataclass(frozen=True)
class Picture:
    name: str
    width: int
    height: int
    split: str | None = None


# Everything a file may be called on every system: no quote, tag or line end, which Windows refuses.
PICTURES = (
    Picture("a & b, 'c'.png", 32, 24),
    Picture("=1+1..é🚗.png", 24, 32),
    Picture("plain.png", 32, 24, split="hold"),
    Picture("nothing drawn.png", 32, 24),
)


def draw(path: Path, width: int, height: int, number: int) -> None:
    rows, columns = np.mgrid[:height, :width]
    pixels = np.stack([columns * _STEP, rows * _STEP, np.full_like(rows, 50 * number)], axis=-1)
    Image.fromarray(pixels.astype(np.uint8)).save(path)


def cut_from(jpeg: bytes) -> str:
    """Which picture this is a part of, its size and its middle: JPEG keeps no pixel as it was."""
    with Image.open(io.BytesIO(jpeg)) as image:
        red, green, blue = np.asarray(image.convert("RGB"), dtype=float).reshape(-1, 3).mean(axis=0)
        size = f"{image.width}x{image.height}"
    middle = f"{_halves(red / _STEP):g}, {_halves(green / _STEP):g}"
    return f"JPEG {size}, the part of picture {round(blue / 50)} around ({middle})"


def _halves(value: float) -> float:
    return round(value * 2) / 2
