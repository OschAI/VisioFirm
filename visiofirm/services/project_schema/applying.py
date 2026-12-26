"""Changing a project's ``project.json`` document."""

from __future__ import annotations

from visiofirm import events
from visiofirm.db import Connection
from visiofirm.db.class_guard import ask
from visiofirm.db.project_schema import insert_schema_version, schema_version_row, sync_columns
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.schema_tasks import sync_tasks
from visiofirm.db.schema_values import map_values
from visiofirm.errors import Conflict
from visiofirm.schema.class_names import with_clean_names
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas.labels import SchemaApplyResult, SchemaImpact, SchemaUpdate
from visiofirm.services.columns import schedule_recompute
from visiofirm.services.etags import check_tag, schema_etag
from visiofirm.services.jobs import JobBackend
from visiofirm.services.project_schema.checking import validate_document
from visiofirm.services.project_schema.class_changes import class_edits
from visiofirm.services.project_schema.impact import compute_impact
from visiofirm.services.project_schema.reading import read_schema


def apply_schema(
    repo: ProjectRepository,
    body: SchemaUpdate,
    *,
    if_match: str | None = None,
    user_id: int | None = None,
    jobs: JobBackend | None = None,
    initial: bool = False,
) -> SchemaApplyResult:
    """Change the project's document, or with ``dry_run`` say what that would do.

    A change that touches work already done is refused with what it touches, until it is confirmed; one
    with ``if_match``, if the schema has another tag by now. ``initial``: the document of a project just
    made, which stays its version 1.
    """
    if body.dry_run:
        return _tried(repo, body.document, if_match)
    # Whoever changes the schema next waits, and what they send is then compared with this.
    with repo.project_scope.changing() as conn:
        current, proposed = _compared(repo, body.document, if_match)
        impact = [] if initial else compute_impact(repo, current, proposed)
        if impact and not body.confirm:
            raise _unconfirmed(impact, current.version)
        version = 1 if initial else current.version + 1
        if not initial and schema_version_row(conn, repo.project_id, current.version) is None:
            insert_schema_version(
                conn, repo.project_id, current.version, current, note="initial", created_by=user_id
            )
        stored, recompute = _store(conn, repo, proposed, body, version)
        insert_schema_version(conn, repo.project_id, version, stored, note=body.note, created_by=user_id)
    if impact:  # what a column is worked out from can be gone, though the column is as it was
        recompute += [column.key for column in stored.columns if column.key not in recompute]
    job_id = schedule_recompute(jobs, repo, recompute)
    if not initial:
        events.emit(
            "schema.updated",
            project_id=repo.project_id,
            target=str(version),
            version=version,
            note=body.note or "",
            tasks=len(stored.tasks),
            fields=len(stored.fields),
            columns=len(stored.columns),
        )
    return SchemaApplyResult(
        applied=True,
        dry_run=False,
        requires_confirmation=False,
        schema_version=version,
        document=stored,
        impact=impact,
        recompute_job_id=job_id,
    )


def _compared(
    repo: ProjectRepository, sent: ProjectSchemaDocument, if_match: str | None
) -> tuple[ProjectSchemaDocument, ProjectSchemaDocument]:
    """The document as it is, and the one sent as it would be stored, once it is one the project can have."""
    current = read_schema(repo)
    check_tag(schema_etag(current.version), if_match, "The schema changed since you read it")
    proposed = with_clean_names(sent, current)
    validate_document(proposed, repo.setup_type.media, scope=repo.project_scope, stored=current)
    ask(repo.project_scope, lambda: class_edits(current, proposed))
    return current, proposed


def _tried(repo: ProjectRepository, sent: ProjectSchemaDocument, if_match: str | None) -> SchemaApplyResult:
    current, proposed = _compared(repo, sent, if_match)
    impact = compute_impact(repo, current, proposed)
    return SchemaApplyResult(
        applied=False,
        dry_run=True,
        requires_confirmation=bool(impact),
        schema_version=current.version,
        document=proposed.model_copy(update={"version": current.version}),
        impact=impact,
    )


def _unconfirmed(impact: list[SchemaImpact], version: int) -> Conflict:
    return Conflict(
        "This schema change removes or retypes data; preview the impact and resend with confirm=true",
        impact=[item.model_dump(mode="json") for item in impact],
        requires_confirmation=True,
        current_version=version,
        strategies=["archive", "map"],
    )


def _store(
    conn: Connection, repo: ProjectRepository, doc: ProjectSchemaDocument, body: SchemaUpdate, version: int
) -> tuple[ProjectSchemaDocument, list[str]]:
    """Make the project what ``doc`` says; the document as it is stored, and the columns to work out again."""
    media = repo.setup_type.media
    if body.strategy == "map":  # whoever saves an object or an answer waits
        repo.project_scope.lock_images(conn)
        repo.project_scope.lock_videos(conn)
    sync_tasks(conn, repo.project_scope, doc, body.strategy, media)
    if body.strategy == "map":
        map_values(conn, repo.project_id, doc, version)
    columns = [
        column.model_copy(update={"format": doc.resolve_format(column), "position": position})
        for position, column in enumerate(doc.columns)
    ]
    recompute = sync_columns(conn, repo.project_scope, columns)
    decided = {
        "version": version,
        "media": media,
        "setup_type": str(repo.setup_type),
        "columns": columns,
    }
    return doc.model_copy(update=decided), recompute
