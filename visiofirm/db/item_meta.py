"""The metadata of one image or video, read and written under one lock: what two people say of it is both kept."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

from pydantic import JsonValue
from sqlalchemy import Connection, select, update

from visiofirm.core.fields import dump_values, load_values
from visiofirm.core.frame_address import is_frame
from visiofirm.db.columns.items import ItemKind
from visiofirm.db.engine import among, atomic, connection, lock_rows, transaction
from visiofirm.db.project_schema import stored_document_fields
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import _now, image, item_response, project_column, video


@contextmanager
def changing_items(items: Collection[tuple[ItemKind, int]]) -> Iterator[Connection]:
    """A transaction that has these items before it reads what it changes of them."""
    with atomic(), transaction() as conn:  # atomic: on SQLite only that keeps others from writing at once
        lock_rows(conn, image.c.id, [item_id for kind, item_id in items if kind == "image"])
        lock_rows(conn, video.c.id, [item_id for kind, item_id in items if kind == "video"])
        yield conn


def items_by_name(scope: ProjectScope) -> dict[str, tuple[ItemKind, int]]:
    """The images and videos of a project by file name; no frame of a video."""
    images = select(image.c.id, image.c.path).where(image.c.project_id == scope.project_id)
    videos = select(video.c.id, video.c.name).where(video.c.project_id == scope.project_id)
    with connection() as conn:
        found: dict[str, tuple[ItemKind, int]] = {
            Path(path).name: ("image", image_id)
            for image_id, path in conn.execute(images)
            if not is_frame(path)
        }
        return found | {name: ("video", video_id) for video_id, name in conn.execute(videos)}


def stored_meta(conn: Connection, kind: ItemKind, item_id: int) -> dict[str, JsonValue] | None:
    """``None`` for an item that is gone."""
    table = video if kind == "video" else image
    row = conn.execute(select(table.c.meta).where(table.c.id == item_id)).first()
    return None if row is None else load_values(row.meta)


def metas_of(conn: Connection, kind: ItemKind, item_ids: Collection[int]) -> dict[int, dict[str, JsonValue]]:
    """The metadata of these items, empty for one without any."""
    table = video if kind == "video" else image
    stored = conn.execute(select(table.c.id, table.c.meta).where(among(table.c.id, item_ids)))
    return {item_id: load_values(meta) for item_id, meta in stored}


def has_item_data(conn: Connection, project_id: int) -> bool:
    """Whether the project says anything of its images besides what is labelled: fields and answers to them,
    custom columns, or metadata."""
    fields, _weights = stored_document_fields(conn, project_id)
    columns = select(project_column.c.id).where(project_column.c.project_id == project_id)
    described = select(image.c.id).where(image.c.project_id == project_id, image.c.meta.is_not(None))
    answered = (
        select(item_response.c.id)
        .join(image, image.c.id == item_response.c.image_id)
        .where(image.c.project_id == project_id)
    )
    found = [conn.execute(any_.limit(1)).first() for any_ in (columns, described, answered)]
    return bool(fields) or any(found)


def store_meta(conn: Connection, kind: ItemKind, item_id: int, meta: Mapping[str, JsonValue]) -> None:
    text = dump_values(meta)
    if kind == "video":
        conn.execute(update(video).where(video.c.id == item_id).values(meta=text))
    else:
        conn.execute(update(image).where(image.c.id == item_id).values(meta=text, updated_at=_now()))
