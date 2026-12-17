"""Database helpers for the project schema, metadata and column definitions."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from pydantic import JsonValue
from sqlalchemy import Connection, delete, insert, select, update
from sqlalchemy.engine import RowMapping

from visiofirm.db.engine import connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import (
    _now,
    project,
    project_column,
    project_schema,
)
from visiofirm.fields import AttributeDef, parse_field_schema
from visiofirm.schema.document import ColumnDoc, ProjectSchemaDocument


# ------------------------------------------------------------------ metadata
def load_meta(text: str | None) -> dict[str, JsonValue]:
    """Read stored item metadata; blank or corrupt reads as empty."""
    if not text:
        return {}
    try:
        raw = json.loads(text)
    except (TypeError, json.JSONDecodeError):
        return {}
    return dict(raw) if isinstance(raw, dict) else {}


def dump_meta(meta: Mapping[str, JsonValue]) -> str | None:
    """Canonical JSON for an item metadata column; ``None`` when empty."""
    if not meta:
        return None
    return json.dumps(dict(sorted(meta.items())), separators=(",", ":"), sort_keys=True)


# ------------------------------------------------------------ schema versions


def stored_document_fields(conn: Connection, project_id: int) -> tuple[list[AttributeDef], dict[str, float]]:
    """The item fields and field weights of the newest stored schema snapshot."""
    row = conn.execute(
        select(project_schema.c.document)
        .where(project_schema.c.project_id == project_id)
        .order_by(project_schema.c.version.desc())
        .limit(1)
    ).scalar_one_or_none()
    if not row:
        return [], {}
    try:
        raw = json.loads(row)
    except json.JSONDecodeError:
        return [], {}
    if not isinstance(raw, dict):
        return [], {}
    try:
        fields = parse_field_schema(raw.get("fields", []))
    except Exception:  # noqa: BLE001 - a corrupt old snapshot must not break reads
        fields = []
    weights_raw = raw.get("field_weights") or {}
    weights = (
        {
            str(key): float(value)
            for key, value in weights_raw.items()
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        }
        if isinstance(weights_raw, dict)
        else {}
    )
    return fields, weights


def schema_version_row(conn: Connection, project_id: int, version: int) -> RowMapping | None:
    return (
        conn.execute(
            select(project_schema).where(
                project_schema.c.project_id == project_id, project_schema.c.version == version
            )
        )
        .mappings()
        .first()
    )


def insert_schema_version(
    conn: Connection,
    project_id: int,
    version: int,
    document: ProjectSchemaDocument | Mapping[str, Any],
    *,
    note: str | None = None,
    created_by: int | None = None,
) -> None:
    parsed = (
        document
        if isinstance(document, ProjectSchemaDocument)
        else ProjectSchemaDocument.model_validate(document)
    )
    payload = parsed.model_dump(mode="json", exclude_none=True)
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


def bump_schema_version(
    repo: ProjectRepository,
    document: ProjectSchemaDocument | None = None,
    *,
    note: str | None = None,
    created_by: int | None = None,
) -> ProjectSchemaDocument:
    """Store ``document`` (or the live document) as the next version and return it."""
    from visiofirm.schema.service import build_document

    with transaction() as conn:
        current = conn.execute(
            select(project.c.schema_version).where(project.c.id == repo.project_id)
        ).scalar_one()
        version = int(current or 1) + 1
        if document is None:
            document = build_document(repo, conn=conn)
        document = document.model_copy(update={"version": version})
        insert_schema_version(conn, repo.project_id, version, document, note=note, created_by=created_by)
    return document


def store_initial_document(repo: ProjectRepository, *, created_by: int | None = None) -> None:
    """Replace any creation-time snapshots with one clean version 1 document."""
    from visiofirm.schema.service import build_document

    document = build_document(repo).model_copy(update={"version": 1})
    with transaction() as conn:
        conn.execute(delete(project_schema).where(project_schema.c.project_id == repo.project_id))
        insert_schema_version(conn, repo.project_id, 1, document, note="initial", created_by=created_by)


# ------------------------------------------------------------------- columns
def column_rows(repo: ProjectRepository, *, conn: Connection | None = None) -> list[RowMapping]:
    statement = (
        select(project_column)
        .where(project_column.c.project_id == repo.project_id)
        .order_by(project_column.c.position, project_column.c.id)
    )
    if conn is not None:
        return list(conn.execute(statement).mappings().all())
    with connection() as own:
        return list(own.execute(statement).mappings().all())


def column_doc_from_row(row: RowMapping) -> ColumnDoc:
    return ColumnDoc.model_validate(
        {
            "key": row["key"],
            "name": row["name"],
            "source": json.loads(row["source"]),
            "format": row["format"],
            "position": row["position"],
            "sortable": bool(row["sortable"]),
            "filterable": bool(row["filterable"]),
            "show_in_grid": bool(row["show_in_grid"]),
            "show_in_editor": bool(row["show_in_editor"]),
        }
    )


# ----------------------------------------------------------------- templates
