"""Reading pictures: what one that cannot be read raises, and whether one can."""

from __future__ import annotations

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
        return picture.convert("RGB")


def size_of(path: str | Path) -> tuple[int, int]:
    """Its width and height, as its header has them."""
    with _opened(path) as picture:
        return picture.size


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
