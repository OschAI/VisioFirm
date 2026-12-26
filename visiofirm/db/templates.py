"""Schema documents that people saved as templates; the built-in ones ship in :mod:`visiofirm.schema.templates`."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, insert, select
from sqlalchemy.engine import Row, RowMapping

from visiofirm.db.engine import connection, transaction
from visiofirm.db.tables import _now, template
from visiofirm.domain import Media
from visiofirm.errors import AlreadyStored, Conflict

ATTEMPTS = 5  # to find a key that nobody takes at the same moment


@dataclass(frozen=True, slots=True)
class SavedTemplate:
    key: str
    name: str
    description: str
    media: Media
    document: str  # a project.json
    created_by: int | None
    created_at: datetime


def all_saved() -> list[SavedTemplate]:
    """By name."""
    with connection() as conn:
        rows = conn.execute(select(template).order_by(template.c.name, template.c.id)).mappings()
        return [_saved(row) for row in rows]


def find(key: str) -> SavedTemplate | None:
    with connection() as conn:
        row = conn.execute(select(template).where(template.c.key == key)).mappings().first()
    return None if row is None else _saved(row)


def add(
    choose_key: Callable[[Collection[str]], str],
    *,
    name: str,
    description: str,
    media: Media,
    document: str,
    created_by: int | None,
) -> SavedTemplate:
    """A new template under the key that ``choose_key`` gives, told those in use.

    It is asked again when another template took the key in between.
    """
    values = {
        "name": name,
        "description": description,
        "media": media,
        "document": document,
        "builtin": False,
        "created_by": created_by,
        "created_at": _now(),
    }
    for _ in range(ATTEMPTS):
        try:
            with transaction() as conn:
                key = choose_key(set(conn.execute(select(template.c.key)).scalars()))
                made: Row[int] | None = conn.execute(
                    insert(template).values(key=key, **values)
                ).inserted_primary_key
                assert made is not None
                row = conn.execute(select(template).where(template.c.id == made[0])).mappings().one()
            return _saved(row)
        except AlreadyStored:
            continue
    raise Conflict("Others are saving templates of this name; try again", name=name)


def remove(key: str, check: Callable[[int | None], None]) -> bool:
    """Delete a template unless ``check``, told who made it, raises; whether there was one."""
    with transaction() as conn:
        found = conn.execute(
            select(template.c.id, template.c.created_by).where(template.c.key == key)
        ).first()
        if found is None:
            return False
        check(found.created_by)
        conn.execute(delete(template).where(template.c.key == key))
    return True


def _saved(row: RowMapping) -> SavedTemplate:
    return SavedTemplate(
        key=row["key"],
        name=row["name"],
        description=row["description"],
        media=row["media"],
        document=row["document"],
        created_by=row["created_by"],
        created_at=row["created_at"],
    )
