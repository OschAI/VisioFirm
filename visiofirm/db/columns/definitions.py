"""The custom columns a project defines, at most :data:`~visiofirm.schema.document.MAX_COLUMNS`."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from sqlalchemy import Connection, Select, delete, insert, select, update

from visiofirm.db.engine import connection
from visiofirm.db.tables import _now, project_column
from visiofirm.schema.document import ColumnDoc
from visiofirm.schemas.labels import ProjectColumnOut

if TYPE_CHECKING:
    from visiofirm.db.scope import ProjectScope

# Formats whose values are compared and sorted by their number.
NUMERIC_FORMATS = frozenset({"number", "percent", "ratio", "boolean"})


def project_columns(conn: Connection, scope: ProjectScope) -> list[ProjectColumnOut]:
    """In the order they are shown."""
    return _read(conn, _of_project(scope).order_by(project_column.c.position, project_column.c.id))


def hold_columns(conn: Connection, scope: ProjectScope) -> list[ProjectColumnOut]:
    """Those still there, which stay until the transaction ends: whoever deletes one waits."""
    return _read(
        conn, _of_project(scope).order_by(project_column.c.id).with_for_update(read=True, key_share=True)
    )


def _of_project(scope: ProjectScope) -> Select[tuple[object, ...]]:
    return select(project_column).where(project_column.c.project_id == scope.project_id)


def _read(conn: Connection, statement: Select[tuple[object, ...]]) -> list[ProjectColumnOut]:
    return [
        ProjectColumnOut(
            id=row["id"],
            key=row["key"],
            name=row["name"],
            source=json.loads(row["source"]),
            format=row["format"],
            position=row["position"],
            sortable=row["sortable"],
            filterable=row["filterable"],
            show_in_grid=row["show_in_grid"],
            show_in_editor=row["show_in_editor"],
        )
        for row in conn.execute(statement).mappings()
    ]


def list_columns(scope: ProjectScope) -> list[ProjectColumnOut]:
    """:func:`project_columns` for a caller without a connection."""
    with connection() as conn:
        return project_columns(conn, scope)


def add_column(conn: Connection, scope: ProjectScope, column: ColumnDoc) -> ProjectColumnOut:
    """Store a new column, whose format and position are decided."""
    column_id = conn.execute(
        insert(project_column)
        .values(project_id=scope.project_id, created_at=_now(), **_stored(column))
        .returning(project_column.c.id)
    ).scalar_one()
    return ProjectColumnOut.model_validate({"id": column_id, **column.model_dump()})


def store_column(conn: Connection, column: ProjectColumnOut) -> None:
    """Replace the column that has this id."""
    conn.execute(
        update(project_column)
        .where(project_column.c.id == column.id)
        .values(updated_at=_now(), **_stored(column))
    )


def delete_column(conn: Connection, scope: ProjectScope, key: str) -> bool:
    """Delete a column with its values; whether there was one."""
    named = (project_column.c.project_id == scope.project_id, project_column.c.key == key)
    return conn.execute(delete(project_column).where(*named)).rowcount > 0


def _stored(column: ColumnDoc | ProjectColumnOut) -> dict[str, str | int | bool | None]:
    source = column.source.model_dump(mode="json", exclude_none=True)
    return {
        "key": column.key,
        "name": column.name,
        "source": json.dumps(source, separators=(",", ":")),
        "format": column.format,
        "position": column.position,
        "sortable": column.sortable,
        "filterable": column.filterable,
        "show_in_grid": column.show_in_grid,
        "show_in_editor": column.show_in_editor,
    }


def is_redefined(before: ProjectColumnOut, after: ProjectColumnOut) -> bool:
    """Whether its values have to be worked out again."""
    return (before.source, before.format) != (after.source, after.format)
