"""What a file or folder may be called on every system the server runs on."""

from __future__ import annotations

import unicodedata

from visiofirm.errors import ValidationFailed

# Linux caps a single path component at 255 bytes; a longer name reaches the
# filesystem and raises OSError(ENAMETOOLONG) from deep inside pathlib, which
# surfaces to the client as an opaque 500 instead of "that name is too long".
MAX_NAME_BYTES = 255

# What a file name may not contain on any platform the server runs on:
# separators, and the characters Windows reserves (":" opens a data stream).
_UNSAFE_IN_NAME = frozenset('/\\<>:"|?*')


def is_lost_in_an_address(name: str) -> bool:
    """Whether the name, or a part of it between slashes, is only dots.

    Browsers take ``.`` and ``..`` out of an address, written ``%2e`` too, and ask for what is left.
    """
    return any(part and not part.strip(".") for part in name.strip().split("/"))


def safe_filename(name: str) -> str:
    """An uploaded file's name, kept in any script, or ValidationFailed.

    werkzeug's ``secure_filename`` keeps ASCII only, which turns ``街景.jpg``
    into ``jpg``. Refused instead of rewritten: separators and reserved
    characters (no path traversal), control characters, and a leading dot
    (hidden files are skipped on import).
    """
    clean = unicodedata.normalize("NFC", name).strip()
    if (
        not clean
        or clean.startswith(".")
        or any(c in _UNSAFE_IN_NAME or unicodedata.category(c) == "Cc" for c in clean)
    ):
        raise ValidationFailed("Malformed filename", filename=name[:80])
    if len(clean.encode("utf-8")) > MAX_NAME_BYTES:
        raise ValidationFailed("Filename is too long", limit_bytes=MAX_NAME_BYTES, given=len(clean))
    return clean


def filename_of(title: str) -> str:
    """The beginning of a file's name made of a title, in any script: what no name may contain becomes ``_``."""
    kept = "".join(
        "_" if c in _UNSAFE_IN_NAME or unicodedata.category(c) == "Cc" else c
        for c in unicodedata.normalize("NFC", title)
    )
    # Room is left for what is added to it.
    return kept.strip().lstrip(".").encode("utf-8")[:200].decode("utf-8", "ignore")


def folder_key(name: str) -> str:
    """The same for two names that macOS or Windows takes for one: by case, or by how an accent is written."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", name).casefold())
