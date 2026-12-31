"""Reading pictures: upright, as a person sees them, and what one that cannot be read raises.

A camera may store a picture lying on its side or upside down, with a word in its EXIF that says how to turn it.
Browsers do so. Pillow does not, so whatever opens one of a project's pictures does it here.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from PIL import Image

from visiofirm.config import VALID_SCENE_EXTENSIONS
from visiofirm.errors import ValidationFailed

# Once Ultralytics is loaded, Pillow's ``Image.open`` is its own: for a file that is no picture it looks
# for a HEIF package, and fails with an ImportError where that is not installed. A PNG broken after its
# header is a SyntaxError or an EOFError, and a gigantic picture an error of its own.
UNREADABLE = (OSError, ValueError, SyntaxError, EOFError, ImportError, Image.DecompressionBombError)


_ORIENTATION = 0x0112
_TURNS = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}
_ONTO_ITS_SIDE = {_TURNS[number] for number in (5, 6, 7, 8)}


def why_unreadable(error: Exception) -> str:
    """For the one who sent the file, in words that go after its name."""
    if isinstance(error, Image.DecompressionBombError):  # Pillow raises it at twice the size it warns of
        return f"too large: an image can have {2 * (Image.MAX_IMAGE_PIXELS or 0):,} pixels at most"
    return "not a readable image"


def is_picture(path: str | Path) -> bool:
    """Whether the file is there and begins as a picture does; its pixels are not read."""
    try:
        with Image.open(path):
            return True
    except UNREADABLE:
        return False


def read_rgb(path: str | Path) -> Image.Image:
    """The whole picture, for a model; one that cannot be read is the caller's mistake, not the server's."""
    with _opened(path) as picture:
        return upright(picture).convert("RGB")


def size_of(path: str | Path) -> tuple[int, int]:
    """Its width and height as it is seen; only its header is read."""
    with _opened(path) as picture:
        return upright_size(picture)


def turn_of(path: str | Path) -> Image.Transpose | None:
    """What is done to the stored pixels to see it upright; only its header is read."""
    with _opened(path) as picture:
        return _turn(picture)


def swaps_sides(turn: Image.Transpose | None) -> bool:
    """Whether a picture turned so is as wide as it was high."""
    return turn in _ONTO_ITS_SIDE


def upright(picture: Image.Image) -> Image.Image:
    """The picture as it is seen: itself when it is stored so."""
    turn = _turn(picture)
    if turn is None:
        return picture
    turned = picture.transpose(turn)
    turned.info.pop("exif", None)  # or whoever saves it says that it is to be turned again
    return turned


def upright_size(picture: Image.Image) -> tuple[int, int]:
    width, height = picture.size
    return (height, width) if swaps_sides(_turn(picture)) else (width, height)


def _turn(picture: Image.Image) -> Image.Transpose | None:
    """By the EXIF in the header alone, as browsers do; ``getexif`` would decode a whole PNG to look behind it.

    Chrome and Firefox show a WebP as it is stored, whatever its EXIF says, and so people draw on it.
    """
    if picture.format == "WEBP":
        return None
    said = Image.Exif()
    try:
        said.load(picture.info.get("exif", b""))
        return _TURNS.get(said.get(_ORIENTATION, 1))
    except (*UNREADABLE, LookupError, TypeError, struct.error):  # broken, or no number: as it is stored
        return None


@contextmanager
def _opened(path: str | Path) -> Iterator[Image.Image]:
    try:
        with Image.open(path) as picture:
            yield picture
    except UNREADABLE as exc:
        what = "This picture cannot be read"
        if Path(path).suffix.lower() in VALID_SCENE_EXTENSIONS:
            what = "This is a 3D scene, not a picture"
        elif isinstance(exc, Image.DecompressionBombError):
            what = f"This picture is {why_unreadable(exc)}"
        raise ValidationFailed(what, image=Path(path).name) from exc
