"""The ``project.json`` document of a project, and its versions."""

from __future__ import annotations

from visiofirm.db.engine import connection
from visiofirm.db.project_schema import (
    SchemaVersion,
    build_document,
    current_version,
    schema_version_row,
    schema_versions,
)
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import NotFound
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas.labels import SchemaVersionOut


def schema_version(repo: ProjectRepository) -> int:
    with connection() as conn:
        return current_version(conn, repo.project_id)


def read_schema(repo: ProjectRepository, *, version: int | None = None) -> ProjectSchemaDocument:
    """The document as it is now, or as an older version stored it."""
    with connection() as conn:
        # Of the current version the tables tell: what is stored of it can be from before a task or class changed.
        if version is None or version == current_version(conn, repo.project_id):
            return build_document(conn, repo.project_scope)
        row = schema_version_row(conn, repo.project_id, version)
        if row is None:
            raise NotFound("Schema version not found", version=version)
        return ProjectSchemaDocument.model_validate_json(row.document)


def list_versions(repo: ProjectRepository) -> list[SchemaVersionOut]:
    """Every version, the oldest first."""
    with connection() as conn:
        current = current_version(conn, repo.project_id)
        out = [_listed(row, current) for row in schema_versions(conn, repo.project_id)]
        if not any(version.current for version in out):
            document = build_document(conn, repo.project_scope)
            out.append(_counted(SchemaVersionOut(version=current, current=True), document))
    return sorted(out, key=lambda version: version.version)


def _listed(row: SchemaVersion, current: int) -> SchemaVersionOut:
    listed = SchemaVersionOut(
        version=row.version,
        created_at=row.created_at.isoformat(),
        created_by=row.created_by,
        note=row.note,
        current=row.version == current,
    )
    try:
        return _counted(listed, ProjectSchemaDocument.model_validate_json(row.document))
    except ValueError:  # one that cannot be read any more is listed all the same
        return listed


def _counted(listed: SchemaVersionOut, document: ProjectSchemaDocument) -> SchemaVersionOut:
    counts = {
        "tasks": len(document.tasks),
        "fields": len(document.fields),
        "columns": len(document.columns),
    }
    return listed.model_copy(update=counts)
