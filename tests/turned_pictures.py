"""Pictures that a camera stored turned: what a person sees is always the same, a red block on a tall one."""

from __future__ import annotations

import io

import numpy as np
from PIL import Image

WIDTH, HEIGHT = 80, 128
BLOCK = (16, 80, 32, 24)  # x, y, width, height, as seen
ORIENTATION = 0x0112
# How the pixels lie in the file, by what its EXIF says is to be done to see them upright.
STORED = {
    1: None,
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_90,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_270,
}
SIDEWAYS = (5, 6, 7, 8)


def seen() -> Image.Image:
    pixels = np.full((HEIGHT, WIDTH, 3), 230, dtype=np.uint8)
    x, y, width, height = BLOCK
    pixels[y : y + height, x : x + width] = (220, 20, 20)
    return Image.fromarray(pixels)


def laid(picture: Image.Image, orientation: int) -> Image.Image:
    """The picture as its pixels lie in a file of this orientation."""
    turn = STORED[orientation]
    return picture if turn is None else picture.transpose(turn)


def turned(orientation: int, kind: str = "JPEG", exif: bytes | None = None) -> bytes:
    said = Image.Exif()
    said[ORIENTATION] = orientation
    data = io.BytesIO()
    laid(seen(), orientation).save(data, kind, exif=said.tobytes() if exif is None else exif, quality=95)
    return data.getvalue()


def block_in(picture: Image.Image) -> tuple[float, float, float, float]:
    """Where the red block is, as parts of the picture."""
    pixels = np.asarray(picture.convert("RGB")).astype(int)
    rows, columns = np.nonzero(pixels[:, :, 0] - pixels[:, :, 1] > 100)
    height, width = pixels.shape[:2]
    left, top = columns.min() / width, rows.min() / height
    return left, top, (columns.max() + 1) / width - left, (rows.max() + 1) / height - top


BLOCK_PARTS = (BLOCK[0] / WIDTH, BLOCK[1] / HEIGHT, BLOCK[2] / WIDTH, BLOCK[3] / HEIGHT)
