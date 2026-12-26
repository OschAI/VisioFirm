"""What an archive calls its pictures where their labels are in a file of the same name but for the suffix.

``plain.png`` and ``plain.jpg`` would share ``plain.txt``: the later of them is ``plain_jpg.jpg`` there, and its
labels are ``plain_jpg.txt``. It is so in every export of the project, whichever pictures are in it, and
:data:`LIST` in the archive says which picture each of them is, for people and for the import.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from visiofirm.domain import ImageRecord

LIST = "picture_names.txt"


def shared_names(records: Iterable[ImageRecord]) -> dict[int, str]:
    """By image id, what each picture is called that has the name of another but for the suffix or the case."""
    alike: dict[str, list[ImageRecord]] = {}
    for record in sorted(records, key=lambda record: record.image_id):
        alike.setdefault(Path(record.path).stem.lower(), []).append(record)
    taken = set(alike)
    found: dict[int, str] = {}
    for first, *later in alike.values():
        if later:
            found[first.image_id] = Path(first.path).name
        for record in later:
            stem = _free(Path(record.path), taken)
            taken.add(stem.lower())
            found[record.image_id] = stem + Path(record.path).suffix
    return found


def _free(path: Path, taken: set[str]) -> str:
    stem = wanted = "_".join([path.stem, *path.suffix[1:].split()])
    number = 1
    while stem.lower() in taken:
        number += 1
        stem = f"{wanted}_{number}"
    return stem
