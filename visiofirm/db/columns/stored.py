"""The values of custom columns as they are stored, so that sorting and filtering 100,000 images is one
indexed query: worked out again for the items that change, and read for a page of them."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Sequence
from typing import TYPE_CHECKING

from sqlalchemy import Column, Connection, delete, insert, select

from visiofirm.db.columns.items import ItemKind, read_items
from visiofirm.db.columns.values import column_value_of
from visiofirm.db.engine import among, atomic, connection, lock_rows, transaction
from visiofirm.db.tables import _now, column_value, image, project_column, video
from visiofirm.schemas.images import ColumnValueOut

if TYPE_CHECKING:
    from visiofirm.db.scope import ProjectScope


def _item_column(kind: ItemKind) -> Column[int]:
    return column_value.c.image_id if kind == "image" else column_value.c.video_id


# --------------------------------------------------------------------- write
def refresh_items(conn: Connection, scope: ProjectScope, kind: ItemKind, ids: Sequence[int]) -> None:
    """Work out these items' values again, in the caller's transaction."""
    if not has_columns(conn, scope):
        return
    for batch in batches(kind, ids):
        refresh_values(conn, scope, kind, batch)


def has_columns(conn: Connection, scope: ProjectScope) -> bool:
    of_project = project_column.c.project_id == scope.project_id
    return conn.execute(select(project_column.c.id).where(of_project).limit(1)).first() is not None


def batches(kind: ItemKind, ids: Sequence[int]) -> Iterator[Sequence[int]]:
    """Enough items at a time to save queries, few enough to hold: one video may have 100,000 boxes."""
    size = 200 if kind == "image" else 1
    for start in range(0, len(ids), size):
        yield ids[start : start + size]


def refresh_values(
    conn: Connection,
    scope: ProjectScope,
    kind: ItemKind,
    ids: Sequence[int],
    only: Collection[int] | None = None,
) -> None:
    """Work out these items' values, or those of the columns ``only``, and store them.

    The items are locked before anything is read: two writers of one item take
    turns, so that neither stores values it worked out before the other's change.
    """
    lock_rows(conn, image.c.id if kind == "image" else video.c.id, ids)
    batch = read_items(conn, scope, kind, ids)
    columns = [column for column in batch.columns if only is None or column.id in only]
    item = _item_column(kind)
    of_columns = column_value.c.column_id.in_([column.id for column in columns])
    conn.execute(delete(column_value).where(among(item, ids), of_columns))
    now = _now()
    rows = [
        {
            "column_id": column.id,
            "image_id": item_id if kind == "image" else None,
            "video_id": item_id if kind == "video" else None,
            "num": value.num,
            "text": value.text,
            "updated_at": now,
        }
        for item_id, found in batch.items.items()
        for column in columns
        if (value := column_value_of(batch, found, column)) != ColumnValueOut()
    ]
    if rows:
        conn.execute(insert(column_value), rows)


def refresh_all(
    scope: ProjectScope,
    only: Collection[int] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> int:
    """Work out every item's values, or those of the columns ``only``, a few items at a time; how many items.

    Each batch is stored by itself, so that nobody waits long for an item. ``progress`` is told how many
    of how many are done, before each batch and at the end.
    """
    kind: ItemKind = "video" if scope.setup_type.media == "video" else "image"
    with connection() as conn:
        ids = item_ids(conn, scope, kind)
    done = 0
    for batch in batches(kind, ids):
        if progress is not None:
            progress(done, len(ids))
        # atomic: SQLite would otherwise let another writer in between the reads and the first write.
        with atomic(), transaction() as conn:
            refresh_values(conn, scope, kind, batch, only=only)
        done += len(batch)
    if progress is not None and done:
        progress(done, done)
    return done


def item_ids(conn: Connection, scope: ProjectScope, kind: ItemKind) -> list[int]:
    """Every item of the project that has values."""
    table = video if kind == "video" else image
    found = select(table.c.id).where(table.c.project_id == scope.project_id).order_by(table.c.id)
    return list(conn.execute(found).scalars())


# ---------------------------------------------------------------------- read
def stored_values(
    scope: ProjectScope,
    kind: ItemKind,
    ids: Sequence[int],
    keys: Collection[str] | None = None,
) -> dict[int, dict[str, ColumnValueOut]]:
    """These items' values by column key, of every column or of those named; empty ones too."""
    if not ids:
        return {}
    with connection() as conn:
        return _read_values(conn, scope, kind, ids, keys)


def _read_values(
    conn: Connection,
    scope: ProjectScope,
    kind: ItemKind,
    ids: Sequence[int],
    keys: Collection[str] | None,
) -> dict[int, dict[str, ColumnValueOut]]:
    shown = conn.execute(
        select(project_column.c.id, project_column.c.key)
        .where(project_column.c.project_id == scope.project_id)
        .order_by(project_column.c.position)
    )
    wanted = {column_id: key for column_id, key in shown if keys is None or key in keys}
    if not wanted:
        return {}
    item = _item_column(kind)
    found = {item_id: {key: ColumnValueOut() for key in wanted.values()} for item_id in ids}
    for row in conn.execute(
        select(column_value).where(column_value.c.column_id.in_(list(wanted)), among(item, ids))
    ).mappings():
        found[row[item]][wanted[row["column_id"]]] = ColumnValueOut(num=row["num"], text=row["text"])
    return found
