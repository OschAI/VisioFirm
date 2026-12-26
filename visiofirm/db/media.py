"""The records of a project's files, images and videos alike: which names are taken, and taking a record back."""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import delete, exists, or_, select, union

from visiofirm.db.engine import among, atomic, connection, transaction
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import frame, image, metadata, video

# What the server works out by itself or keeps for a moment. Rows elsewhere are somebody's work.
_NOT_WORK = {"column_value", "depth_map", "image_embedding", "annotation_time", "image_claim", "frame"}


def recorded(scope: ProjectScope | None, paths: Collection[str], *, others: bool = False) -> set[str]:
    """Those of these paths that an image or a video of the project has; without one, of any project.

    With ``others``, of any project but this one.
    """
    found: set[str] = set()
    if not paths:
        return found
    with connection() as conn:
        for table in (image, video):
            named = select(table.c.path).where(among(table.c.path, paths))
            if scope is not None:
                mine = table.c.project_id == scope.project_id
                named = named.where(~mine if others else mine)
            found.update(conn.execute(named).scalars())
    return found


def files_of(scope: ProjectScope) -> set[str]:
    """The files that the project's records name, but for those that another project's name too.

    A frame has no file of its own.
    """
    is_frame = exists().where(frame.c.image_id == image.c.id)
    mine = union(
        select(image.c.path).where(image.c.project_id == scope.project_id, ~is_frame),
        select(video.c.path).where(video.c.project_id == scope.project_id),
    )
    with connection() as conn:
        found = set(conn.execute(mine).scalars())
        for table in (image, video):
            theirs = select(table.c.path).where(
                table.c.project_id != scope.project_id, table.c.path.in_(mine)
            )
            found.difference_update(conn.execute(theirs).scalars())
    return found


def withdraw(scope: ProjectScope, path: str, *, clip: bool) -> bool:
    """Remove a record just made, unless somebody has worked on it since."""
    table = video if clip else image
    with atomic(), transaction() as conn:
        mine = select(table.c.id).where(table.c.project_id == scope.project_id, table.c.path == path)
        # Whoever is saving work on it holds its row: they are waited for, and seen below.
        item_id = conn.execute(mine.with_for_update()).scalar_one_or_none()
        worked_on = [
            exists().where(key.parent == item_id)
            for other in metadata.tables.values()
            for key in other.foreign_keys
            if key.references(table) and other.name not in _NOT_WORK
        ]
        if not clip:
            touched = or_(image.c.stage != "new", image.c.meta.is_not(None), image.c.split.is_not(None))
            worked_on.append(exists().where(image.c.id == item_id, touched))
        if conn.execute(select(or_(*worked_on))).scalar_one():
            return False
        conn.execute(delete(table).where(table.c.id == item_id))
        return True
