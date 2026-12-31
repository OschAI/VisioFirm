"""The sizes of pictures added before 2.0.1: those of the pixels as they are stored, not as a person sees them."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import Connection, delete, exists, select, update

from visiofirm.db import settings
from visiofirm.db.engine import atomic, connection, is_sqlite
from visiofirm.db.tables import annotation, annotation_set, depth_map, frame, image, set_annotation
from visiofirm.domain import Mask

_LOOKED_AT = "upright_sizes"  # the id of the last picture that was looked at, or _ALL
_ALL = "all"
AT_ONCE = 100


@dataclass(frozen=True, slots=True)
class Before:
    image_id: int
    path: str


def next_ones(after: int, project_id: int | None = None) -> list[Before]:
    """The pictures with the next ids, of one project or of all. Frames and 3D scenes are none."""
    is_frame = exists().where(frame.c.image_id == image.c.id)
    query = select(image.c.id, image.c.path).where(image.c.id > after, image.c.width > 0, ~is_frame)
    if project_id is not None:
        query = query.where(image.c.project_id == project_id)
    with connection() as conn:
        return [Before(*row) for row in conn.execute(query.order_by(image.c.id).limit(AT_ONCE))]


def looked_at() -> int | None:
    """The id of the last one that was looked at; None once all were."""
    said = settings.install_get(_LOOKED_AT, 0)
    return said if isinstance(said, int) else None


def note(image_id: int | None) -> None:
    """Go on after this one, also in another process; None when there is no more."""
    settings.install_put(_LOOKED_AT, _ALL if image_id is None else image_id)


def correct(image_id: int, seen: tuple[int, int], turn_mask: Callable[[Mask], Mask]) -> bool:
    """Store the size as it is ``seen``, for a picture whose pixels are not stored so; whether it was another.

    Masks have the size of what they were made for: those of the stored pixels are turned with it. Other labels
    do not tell. The depth estimated for the stored pixels goes, and is estimated again when it is asked for.
    """
    with atomic(), connection() as conn:
        row = select(image.c.width, image.c.height).where(image.c.id == image_id)
        held = conn.execute(row if is_sqlite(conn) else row.with_for_update()).first()
        if held is None:
            return False
        conn.execute(delete(depth_map).where(depth_map.c.image_id == image_id))
        if (held.width, held.height) == seen or (held.height, held.width) != seen:
            return False
        conn.execute(update(image).where(image.c.id == image_id).values(width=seen[0], height=seen[1]))
        _turn_masks(conn, image_id, (held.width, held.height), turn_mask)
    return True


def _turn_masks(
    conn: Connection, image_id: int, stored: tuple[int, int], turn_mask: Callable[[Mask], Mask]
) -> None:
    of_image = select(annotation_set.c.id).where(annotation_set.c.image_id == image_id)
    for table, mine in (
        (annotation, annotation.c.image_id == image_id),
        (set_annotation, set_annotation.c.set_id.in_(of_image)),
    ):
        rows = conn.execute(
            select(table.c.id, table.c.segmentation).where(mine, table.c.kind == "mask")
        ).all()
        for row_id, segmentation in rows:
            mask = Mask.from_values(json.loads(segmentation))
            if (mask.width, mask.height) != stored:
                continue
            turned = turn_mask(mask)
            box = turned.bbox
            place = {} if box is None else dict(zip(("x", "y", "width", "height"), box.xywh, strict=True))
            values = {"segmentation": json.dumps(turned.as_values()), **place}
            conn.execute(update(table).where(table.c.id == row_id).values(values))
