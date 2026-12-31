"""What VisioFirm before 2.0.1 took from the stored pixels of a picture that is seen turned (EXIF orientation).

Its size and the masks made for it are corrected once: beside the running server for all pictures, which go on
where a stopped process ended, and for one project before what needs them. Boxes and outlines do not say
whether a person drew them on the picture as it is seen, or a model on the stored pixels: they stay.
"""

from __future__ import annotations

import logging
import threading
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path

from visiofirm.core.pictures import size_of, swaps_sides, turn_of
from visiofirm.db import picture_sizes
from visiofirm.db.engine import let_others_write
from visiofirm.db.removal_lock import held_for_sizes
from visiofirm.domain import Annotation, ImageRecord
from visiofirm.errors import StorageFull, StorageUnavailable, ValidationFailed
from visiofirm.services import semantic
from visiofirm.storage import BorrowedFiles

logger = logging.getLogger(__name__)


def settle_later() -> None:
    """Beside the server, which starts at once however many pictures there are and wherever they lie."""
    threading.Thread(target=_settle_all, name="visiofirm-sizes", daemon=True).start()


def _settle_all() -> None:
    if picture_sizes.looked_at() is None:
        return
    with held_for_sizes() as free:
        if not free:  # another process is at it
            return
        try:
            settle()
        except (StorageFull, StorageUnavailable):
            logger.warning(
                "Could not look at every picture's orientation; the next start goes on", exc_info=True
            )


def settle(project_id: int | None = None) -> None:
    """Correct the pictures nobody has looked at yet, of one project or of all."""
    after = picture_sizes.looked_at()
    if after is None:
        return
    turned: Counter[str] = Counter()
    with BorrowedFiles() as files:
        while found := picture_sizes.next_ones(after, project_id):
            for each in found:
                if _corrected(each, files):
                    turned[Path(each.path).parent.parent.name] += 1
            after = found[-1].image_id
            if project_id is None:
                picture_sizes.note(after)
                let_others_write()
    if project_id is None:
        picture_sizes.note(None)
    for folder, count in turned.items():
        logger.warning(
            "%s: the size of %d pictures is now that of what is seen (EXIF orientation). What models found on "
            "them before was for the picture on its side: run them again",
            folder,
            count,
        )


def _corrected(picture: picture_sizes.Before, files: BorrowedFiles) -> bool:
    try:
        path = files.path(picture.path)
        if (turn := turn_of(path)) is None:
            return False
        seen = size_of(path)
    except (FileNotFoundError, ValidationFailed):  # gone or broken: nobody sees it either
        return False
    return picture_sizes.correct(picture.image_id, seen, partial(semantic.turned, turn=turn))


def masks_as_seen(record: ImageRecord, held: Sequence[Annotation]) -> list[Annotation]:
    """An image's objects, the masks that a version from before has for the stored pixels turned."""
    on_side = (record.width, record.height)
    if record.width == record.height or not any(
        a.mask is not None and (a.mask.height, a.mask.width) == on_side for a in held
    ):
        return list(held)
    with BorrowedFiles() as files:
        turn = turn_of(files.path(record.path))
    if turn is None or not swaps_sides(turn):
        return list(held)
    return [
        replace(a, mask=semantic.turned(a.mask, turn))
        if a.mask is not None and (a.mask.height, a.mask.width) == on_side
        else a
        for a in held
    ]
