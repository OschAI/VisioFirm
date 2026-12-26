"""Custom grid columns: what a person may define, and the job that works their values out again.

The columns and their values are stored by :mod:`visiofirm.db.columns`. Item saves refresh the
item's values; a definition change recomputes the project through a background job
(``recompute_columns``).
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable, Collection, Sequence
from contextlib import AbstractContextManager
from functools import partial

from visiofirm import events
from visiofirm.accounts.access import project_root
from visiofirm.core import actor
from visiofirm.db.columns import stale
from visiofirm.db.columns.definitions import (
    add_column,
    is_redefined,
    project_columns,
    store_column,
)
from visiofirm.db.columns.definitions import delete_column as delete_stored_column
from visiofirm.db.columns.stored import refresh_all
from visiofirm.db.engine import connection
from visiofirm.db.project_schema import build_document, record_change
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import run_exists
from visiofirm.db.scope import ProjectScope
from visiofirm.errors import Conflict, LimitExceeded, NotFound, ValidationFailed, VisioFirmError
from visiofirm.schema.column_builders import column_key
from visiofirm.schema.document import (
    MAX_COLUMNS,
    AggregateColumnSource,
    AgreementColumnSource,
    ColumnDoc,
    ColumnSource,
    CountColumnSource,
    FieldColumnSource,
    MetaColumnSource,
    ProjectSchemaDocument,
)
from visiofirm.schemas.labels import ColumnCreate, ColumnUpdate, ProjectColumnOut
from visiofirm.services.jobs import Job, JobBackend, JobHandle

logger = logging.getLogger(__name__)

LOOK_AGAIN_SECONDS = 30.0  # for columns that another server left


# ----------------------------------------------------------- what a column shows
def check_source(source: ColumnSource, doc: ProjectSchemaDocument, scope: ProjectScope | None = None) -> None:
    """Refuse a source that names what ``doc`` does not have, or a run that is not the project's.

    Without a project, as for a template, a run goes unchecked.
    """
    if isinstance(source, MetaColumnSource):
        return
    if isinstance(source, FieldColumnSource):
        if not _has_field(doc, source.field):
            raise ValidationFailed("A column source names an unknown item field", field=source.field)
    elif isinstance(source, AgreementColumnSource):
        _check_agreement(source, doc)
    elif isinstance(source, CountColumnSource):
        _check_class(source, doc, "A column source names an unknown task")
    elif isinstance(source, AggregateColumnSource):
        _check_class(source, doc, "An aggregate column names an unknown task")
        _check_aggregate(source, doc)
    else:
        if not _has_task(doc, source.task):
            raise ValidationFailed("A prediction column names an unknown task", task=source.task)
        if source.run_id is not None and scope is not None and not run_exists(scope, source.run_id):
            raise ValidationFailed("The prediction column names an unknown run", run_id=source.run_id)


def _has_field(doc: ProjectSchemaDocument, key: str) -> bool:
    return any(defn.key == key for defn in doc.fields)


def _has_task(doc: ProjectSchemaDocument, key: str) -> bool:
    return any(task.key == key for task in doc.tasks)


def _check_agreement(source: AgreementColumnSource, doc: ProjectSchemaDocument) -> None:
    if (source.task is None) == (source.field is None):
        raise ValidationFailed("An agreement column needs exactly one of task or item field")
    if source.task is not None and not _has_task(doc, source.task):
        raise ValidationFailed("An agreement column names an unknown task", task=source.task)
    if source.field is not None and not _has_field(doc, source.field):
        raise ValidationFailed("An agreement column names an unknown item field", field=source.field)


def _check_class(
    source: CountColumnSource | AggregateColumnSource, doc: ProjectSchemaDocument, unknown_task: str
) -> None:
    task = next((task for task in doc.tasks if task.key == source.task), None)
    if task is None:
        raise ValidationFailed(unknown_task, task=source.task)
    if source.cls is not None and source.cls not in {c.name for c in task.classes}:
        raise ValidationFailed("The task has no such class", task=source.task, cls=source.cls)


def _check_aggregate(source: AggregateColumnSource, doc: ProjectSchemaDocument) -> None:
    if source.op in ("count", "text_ratio", "text_count"):
        return
    if not source.field:
        raise ValidationFailed("This aggregate needs an attribute field", op=source.op)
    known = {
        attribute.key
        for task in doc.tasks
        for cls in task.classes
        if task.key == source.task and source.cls in (None, cls.name)
        for attribute in cls.attributes
    }
    if source.field not in known:
        raise ValidationFailed(
            "The task's classes have no such attribute", task=source.task, field=source.field
        )


# ----------------------------------------------------------------- definitions
# Each change waits for the one before it and then reads the columns: read before, another person's
# change in between would be written over, and an eleventh column could be added. It stores the schema's
# new version before it lets the next one go on.
def create_column(
    repo: ProjectRepository, body: ColumnCreate, *, user_id: int | None = None
) -> ProjectColumnOut:
    scope = repo.project_scope
    with scope.changing() as conn:
        doc = build_document(conn, scope)
        check_source(body.source, doc, scope)
        if len(doc.columns) >= MAX_COLUMNS:
            raise LimitExceeded(
                "A project has at most 10 custom columns", limit=MAX_COLUMNS, existing=len(doc.columns)
            )
        key = body.key or column_key(body.name)
        if any(column.key == key for column in doc.columns):
            raise Conflict("A column with this key already exists", column=key)
        wanted = ColumnDoc.model_validate({**body.model_dump(), "key": key})
        last = max((column.position or 0 for column in doc.columns), default=-1)
        decided = {
            "format": doc.resolve_format(wanted),
            "position": last + 1 if wanted.position is None else wanted.position,
        }
        created = add_column(conn, scope, wanted.model_copy(update=decided))
        record_change(conn, scope, note=f"column added: {key}", created_by=user_id)
    events.emit("column.created", project_id=repo.project_id, target=key, name=body.name)
    return created


def update_column(
    repo: ProjectRepository, key: str, body: ColumnUpdate, *, user_id: int | None = None
) -> tuple[ProjectColumnOut, bool]:
    """Update a column; returns it and whether its definition changed (needs a recompute)."""
    scope = repo.project_scope
    with scope.changing() as conn:
        column = next((column for column in project_columns(conn, scope) if column.key == key), None)
        if column is None:
            raise NotFound("Column not found", column=key)
        given = body.model_dump(exclude_none=True, exclude={"source"})
        if body.source is not None:
            doc = build_document(conn, scope)
            check_source(body.source, doc, scope)
            renamed = ColumnDoc(
                key=key, name=body.name or column.name, source=body.source, format=body.format
            )
            given |= {"source": body.source, "format": doc.resolve_format(renamed)}
        updated = column.model_copy(update=given)
        store_column(conn, updated)
        record_change(conn, scope, note=f"column updated: {key}", created_by=user_id)
    redefined = is_redefined(column, updated)
    events.emit("column.updated", project_id=repo.project_id, target=key, definition=redefined)
    return updated, redefined


def delete_column(repo: ProjectRepository, key: str, *, user_id: int | None = None) -> None:
    scope = repo.project_scope
    with scope.changing() as conn:
        if not delete_stored_column(conn, scope, key):
            raise NotFound("Column not found", column=key)
        record_change(conn, scope, note=f"column deleted: {key}", created_by=user_id)
    events.emit("column.deleted", project_id=repo.project_id, target=key)


# --------------------------------------------------------------------- values
def schedule_recompute(jobs: JobBackend | None, repo: ProjectRepository, keys: Sequence[str]) -> str | None:
    """Recompute the named columns in a background job and return its id; here and now without a runner."""
    if not keys:
        return None
    if jobs is None:
        recompute_all(repo, keys=keys)
        return None
    return _submit(jobs, repo, keys).id


def _submit(jobs: JobBackend, repo: ProjectRepository, keys: Sequence[str] = ()) -> Job:
    """A job that recomputes the named columns, or all of them if they were left."""
    who = actor.current()

    def work(handle: JobHandle) -> dict[str, int]:
        with actor.acting_as(who):
            return recompute_in_job(repo, keys, handle)

    return jobs.submit(
        "recompute_columns",
        f"columns:{repo.folder}:{uuid.uuid4().hex[:8]}",
        work,
        payload={"project": repo.folder, "keys": list(keys)},
        project=repo.folder,
        right=None,  # the columns are there, and stay without values otherwise
    )


def recompute_in_job(repo: ProjectRepository, keys: Sequence[str], handle: JobHandle) -> dict[str, int]:
    """The work of :func:`_submit`'s job, here or in a worker."""
    if not keys and stale.token(repo.project_scope) is None:
        return {"items": 0, "columns": 0}  # it waited so long that another was submitted, and that one did it
    return recompute_all(repo, keys=keys or None, handle=handle)


def recompute_all(
    repo: ProjectRepository, *, keys: Collection[str] | None = None, handle: JobHandle | None = None
) -> dict[str, int]:
    """Recompute every item's value for the project's columns (or those named)."""
    scope = repo.project_scope
    with connection() as conn:
        chosen = {column.id for column in project_columns(conn, scope) if keys is None or column.key in keys}
    progress = None if handle is None else partial(_report, handle)
    if keys is None:
        items = stale.refresh_left(scope, progress)
    else:
        items = refresh_all(scope, chosen, progress) if chosen else 0
    return {"items": items if chosen else 0, "columns": len(chosen)}


def _report(handle: JobHandle, done: int, total: int) -> None:
    if done < total:
        handle.raise_if_cancelled()
    handle.progress(100.0 * done / total, f"{done} of {total} items", done=done, total=total, items="items")


# ----------------------------------------------- after a change of many images
def refreshed_in_jobs(jobs: JobBackend) -> AbstractContextManager[None]:
    """While the server runs, the columns that a change of many images leaves are refreshed in a job."""
    return stale.refreshed_by(lambda scope: _submit(jobs, ProjectRepository(scope.project_id, scope.root)))


def looking_again(jobs: JobBackend) -> Callable[[], None]:
    """What calls :func:`refresh_left` when it is called itself, but not more often than every half minute."""
    looked = time.monotonic()

    def look() -> None:
        nonlocal looked
        if time.monotonic() - looked >= LOOK_AGAIN_SECONDS:
            looked = time.monotonic()  # first: what fails is not tried again at once
            refresh_left(jobs)

    return look


def refresh_left(jobs: JobBackend) -> None:
    """Refresh what was left and nobody got to: the server that was to has stopped, or its job failed.

    A project that cannot be is tried again after a while, and the others are not kept waiting. Jobs
    that cannot be reached end the look: each try may wait long for an answer, in a thread with other work.
    """
    known: tuple[type[Exception], ...] = (VisioFirmError, *jobs.unavailable)
    for project_id, folder in stale.due():
        try:
            if stale.claim(project_id):
                _submit(jobs, ProjectRepository.open(project_root(folder)))
        except known as error:
            logger.warning("Could not refresh the columns left in project %s", folder, exc_info=True)
            if isinstance(error, jobs.unavailable):
                return
