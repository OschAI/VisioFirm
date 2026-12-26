"""A project's schema document in the database: built from its tables, and kept version by version.

What a change of it needs, and does to the data, is in :mod:`visiofirm.services.project_schema`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import JsonValue
from sqlalchemy import Connection, delete, insert, select, update
from sqlalchemy.engine import RowMapping

from visiofirm.core.fields import AttributeDef, load_attribute_schema, parse_field_schema
from visiofirm.core.skeletons import load_skeleton
from visiofirm.db.columns.definitions import (
    add_column,
    delete_column,
    is_redefined,
    project_columns,
    store_column,
)
from visiofirm.db.tables import (
    _now,
    project,
    project_class,
    project_schema,
    project_task,
)
from visiofirm.domain import Media, SetupType
from visiofirm.schema.document import ClassDoc, ColumnDoc, ProjectSchemaDocument, TaskDoc
from visiofirm.schemas.labels import ProjectColumnOut

if TYPE_CHECKING:
    from visiofirm.db.scope import ProjectScope


# ------------------------------------------------------- the newest snapshot
def _newest_snapshot(conn: Connection, project_id: int) -> dict[str, JsonValue]:
    """The newest stored document as it was written; none, or a corrupt one, reads as empty."""
    text = conn.execute(
        select(project_schema.c.document)
        .where(project_schema.c.project_id == project_id)
        .order_by(project_schema.c.version.desc())
        .limit(1)
    ).scalar_one_or_none()
    try:
        raw = json.loads(text) if text else {}
    except json.JSONDecodeError:
        return {}
    return raw if isinstance(raw, dict) else {}


def _numbers(raw: Mapping[str, JsonValue]) -> dict[str, float]:
    """The entries that are numbers."""
    return {
        key: float(value)
        for key, value in raw.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }


def stored_document_fields(conn: Connection, project_id: int) -> tuple[list[AttributeDef], dict[str, float]]:
    """The item fields and field weights of the newest stored schema snapshot."""
    raw = _newest_snapshot(conn, project_id)
    try:
        fields = parse_field_schema(raw.get("fields", []))
    except Exception:  # a corrupt old snapshot must not break reads
        fields = []
    weights = raw.get("field_weights")
    return fields, _numbers(weights) if isinstance(weights, dict) else {}


def _stored_task_weights(conn: Connection, project_id: int) -> dict[str, float]:
    """The agreement weight of each task, by key, in the newest stored schema snapshot."""
    tasks = _newest_snapshot(conn, project_id).get("tasks")
    if not isinstance(tasks, list):
        return {}
    return _numbers(
        {
            key: task.get("agreement_weight", 1.0)
            for task in tasks
            if isinstance(task, dict) and isinstance(key := task.get("key"), str)
        }
    )


# -------------------------------------------------------- the live document
def build_document(conn: Connection, scope: ProjectScope) -> ProjectSchemaDocument:
    """The project's current schema document, from the live tables and the latest snapshot's fields."""
    row = conn.execute(
        select(project.c.setup_type, project.c.schema_version).where(project.c.id == scope.project_id)
    ).one()
    setup_type = SetupType(row.setup_type)
    fields, weights = stored_document_fields(conn, scope.project_id)
    return ProjectSchemaDocument(
        version=int(row.schema_version or 1),
        media=setup_type.media,
        setup_type=str(setup_type),
        tasks=_task_docs(conn, scope.project_id, setup_type.media),
        fields=fields,
        columns=[
            ColumnDoc.model_validate(column.model_dump(exclude={"id"}))
            for column in project_columns(conn, scope)
        ],
        field_weights=weights,
    )


def _task_docs(conn: Connection, project_id: int, media: Media) -> list[TaskDoc]:
    """The tasks that are not archived, in order, each with its classes."""
    weights = _stored_task_weights(conn, project_id)
    rows = (
        conn.execute(
            select(project_task)
            .where(project_task.c.project_id == project_id, project_task.c.archived_at.is_(None))
            .order_by(project_task.c.position, project_task.c.id)
        )
        .mappings()
        .all()
    )
    classes = _class_docs(conn, project_id, media)
    return [
        TaskDoc(
            key=row["key"],
            name=row["name"],
            type=row["type_key"],
            config=json.loads(row["config"]) if row["config"] else {},
            classes=classes.get(row["id"], []),
            position=row["position"],
            agreement_weight=weights.get(row["key"], 1.0),
        )
        for row in rows
    ]


def _class_docs(conn: Connection, project_id: int, media: Media) -> dict[int, list[ClassDoc]]:
    """The classes of each task, in order, by the task's id."""
    by_task: dict[int, list[ClassDoc]] = {}
    for row in conn.execute(
        select(project_class)
        .where(project_class.c.project_id == project_id)
        .order_by(project_class.c.position, project_class.c.id)
    ).mappings():
        by_task.setdefault(row["task_id"], []).append(
            ClassDoc(
                name=row["name"],
                attributes=load_attribute_schema(row["attributes"], media=media),
                skeleton=load_skeleton(row["skeleton"]),
                hotkey=row["hotkey"],
            )
        )
    return by_task


# ------------------------------------------------------------------ columns
def sync_columns(conn: Connection, scope: ProjectScope, columns: Sequence[ColumnDoc]) -> list[str]:
    """Make the project's columns these, whose format and position are decided. The project is locked.

    The keys of those whose values have to be worked out.
    """
    wanted = {column.key for column in columns}
    before = {column.key: column for column in project_columns(conn, scope)}
    for old in sorted(before.values(), key=lambda column: column.id):  # as a save holds them
        if old.key not in wanted:
            delete_column(conn, scope, old.key)
    to_compute: list[str] = []
    for column in columns:
        existing = before.get(column.key)
        if existing is None:
            add_column(conn, scope, column)
            to_compute.append(column.key)
            continue
        changed = ProjectColumnOut.model_validate({"id": existing.id, **column.model_dump()})
        if changed != existing:
            store_column(conn, changed)
        if is_redefined(existing, changed):
            to_compute.append(column.key)
    return to_compute


# ----------------------------------------------------------------- versions
@dataclass(frozen=True, slots=True)
class SchemaVersion:
    """A document as it was stored: one of long ago may not be readable any more."""

    version: int
    document: str
    note: str | None
    created_by: int | None
    created_at: datetime


def _version(row: RowMapping) -> SchemaVersion:
    return SchemaVersion(row["version"], row["document"], row["note"], row["created_by"], row["created_at"])


def current_version(conn: Connection, project_id: int) -> int:
    return int(conn.execute(select(project.c.schema_version).where(project.c.id == project_id)).scalar_one())


def schema_version_row(conn: Connection, project_id: int, version: int) -> SchemaVersion | None:
    chosen = (project_schema.c.project_id == project_id, project_schema.c.version == version)
    row = conn.execute(select(project_schema).where(*chosen)).mappings().first()
    return None if row is None else _version(row)


def schema_versions(conn: Connection, project_id: int) -> list[SchemaVersion]:
    """Those that were stored, the oldest first."""
    stored = select(project_schema).where(project_schema.c.project_id == project_id)
    rows = conn.execute(stored.order_by(project_schema.c.version)).mappings()
    return [_version(row) for row in rows]


def insert_schema_version(
    conn: Connection,
    project_id: int,
    version: int,
    document: ProjectSchemaDocument,
    *,
    note: str | None = None,
    created_by: int | None = None,
) -> None:
    """Store ``document`` as this version, which becomes the project's current one."""
    payload = document.model_dump(mode="json", exclude_none=True)
    payload["version"] = version
    conn.execute(
        insert(project_schema).values(
            project_id=project_id,
            version=version,
            document=json.dumps(payload, separators=(",", ":"), sort_keys=True),
            note=note,
            created_by=created_by,
            created_at=_now(),
        )
    )
    conn.execute(update(project).where(project.c.id == project_id).values(schema_version=version))


def record_change(
    conn: Connection, scope: ProjectScope, *, note: str | None = None, created_by: int | None = None
) -> ProjectSchemaDocument:
    """Store the live document as the next version, after a change of a task, class or column, and return it."""
    current = conn.execute(
        select(project.c.schema_version).where(project.c.id == scope.project_id)
    ).scalar_one()
    version = int(current or 1) + 1
    document = build_document(conn, scope).model_copy(update={"version": version})
    insert_schema_version(conn, scope.project_id, version, document, note=note, created_by=created_by)
    return document


def store_initial_document(
    conn: Connection, project_id: int, document: ProjectSchemaDocument, *, created_by: int | None = None
) -> None:
    """Replace any creation-time snapshots with ``document``, as version 1."""
    conn.execute(delete(project_schema).where(project_schema.c.project_id == project_id))
    insert_schema_version(conn, project_id, 1, document, note="initial", created_by=created_by)
