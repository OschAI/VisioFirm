"""The project schema (``project.json``): tasks, item fields, columns and their versions."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Header, Query, Response

from visiofirm.accounts.access import authorise_project
from visiofirm.api.deps import CurrentUser, Jobs, ProjectSetup, ReadableProject
from visiofirm.api.errors import refusals
from visiofirm.errors import PreconditionFailed
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas.labels import SchemaApplyResult, SchemaUpdate, SchemaVersionOut
from visiofirm.services.etags import schema_etag
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import list_versions, read_schema

router = APIRouter(prefix="/projects/{name}", tags=["schema"])


@router.get("/schema", response_model=ProjectSchemaDocument, summary="The project's schema (project.json)")
def get_schema(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    response: Response,
    version: int | None = Query(default=None, ge=1, description="Read an older snapshot."),
) -> ProjectSchemaDocument:
    """Tasks (with their classes and object attributes), item fields, custom columns and field weights.
    The ``ETag`` header changes with every version; send it back as ``If-Match`` when you change the schema."""
    found = read_schema(repo, version=version)
    response.headers["ETag"] = schema_etag(found.version)
    return found


@router.put(
    "/schema",
    response_model=SchemaApplyResult,
    summary="Change the project's schema",
    responses=refusals(PreconditionFailed),
)
def put_schema(
    name: str,
    body: SchemaUpdate,
    user: CurrentUser,
    repo: ProjectSetup,
    jobs: Jobs,
    response: Response,
    dry_run: bool | None = Query(default=None),
    confirm: bool | None = Query(default=None),
    strategy: Literal["archive", "map"] | None = Query(default=None),
    if_match: str | None = Header(default=None),
) -> SchemaApplyResult:
    """Apply a new ``project.json``. Additive changes apply at once; removing or retyping a field,
    option, task or class answers 409 with an impact preview until ``confirm=true`` and a strategy
    (``archive`` keeps old values/tasks; ``map`` reconciles or drops incompatible data). ``dry_run``
    returns the preview without changing anything. ``If-Match`` with the ``ETag`` you read refuses the
    change (412) if someone changed the schema since: without it, what they added is taken away again."""
    authorise_project(repo.folder, user.id, write=True, action="admin")
    overrides: dict[str, object] = {}
    if dry_run is not None:
        overrides["dry_run"] = dry_run
    if confirm is not None:
        overrides["confirm"] = confirm
    if strategy is not None:
        overrides["strategy"] = strategy
    if overrides:
        body = body.model_copy(update=overrides)
    result = apply_schema(repo, body, if_match=if_match, user_id=user.id, jobs=jobs)
    response.headers["ETag"] = schema_etag(result.schema_version)
    return result


@router.get(
    "/schema/versions",
    response_model=list[SchemaVersionOut],
    summary="A project's schema versions",
)
def list_schema_versions(name: str, user: CurrentUser, repo: ReadableProject) -> list[SchemaVersionOut]:
    """Every snapshot of ``project.json``, oldest first, with the current version marked."""
    return list_versions(repo)
