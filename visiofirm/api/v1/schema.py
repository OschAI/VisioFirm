"""The project schema (``project.json``): tasks, item fields, columns and their versions."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query

from visiofirm.api.deps import CurrentUser, Jobs, Projects, ReadableProject, authorise_project
from visiofirm.schema import service as schema_service
from visiofirm.schema.document import ProjectSchemaDocument
from visiofirm.schemas import SchemaApplyResult, SchemaUpdate, SchemaVersionOut

router = APIRouter(prefix="/projects/{name}", tags=["schema"])


@router.get("/schema", response_model=ProjectSchemaDocument, summary="The project's schema (project.json)")
def get_schema(
    name: str,
    user: CurrentUser,
    repo: ReadableProject,
    version: int | None = Query(default=None, ge=1, description="Read an older snapshot."),
) -> ProjectSchemaDocument:
    """Tasks (with their classes and object attributes), item fields, custom columns and field weights."""
    return schema_service.read_schema(repo, version=version)


@router.put("/schema", response_model=SchemaApplyResult, summary="Change the project's schema")
def put_schema(
    name: str,
    body: SchemaUpdate,
    user: CurrentUser,
    repo: Projects,
    jobs: Jobs,
    dry_run: bool | None = Query(default=None),
    confirm: bool | None = Query(default=None),
    strategy: Literal["archive", "map"] | None = Query(default=None),
) -> SchemaApplyResult:
    """Apply a new ``project.json``. Additive changes apply at once; removing or retyping a field,
    option, task or class answers 409 with an impact preview until ``confirm=true`` and a strategy
    (``archive`` keeps old values/tasks; ``map`` reconciles or drops incompatible data). ``dry_run``
    returns the preview without changing anything."""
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
    return schema_service.apply_schema(repo, body, user_id=user.id, jobs=jobs)


@router.get(
    "/schema/versions",
    response_model=list[SchemaVersionOut],
    summary="A project's schema versions",
)
def list_schema_versions(name: str, user: CurrentUser, repo: ReadableProject) -> list[SchemaVersionOut]:
    """Every snapshot of ``project.json``, oldest first, with the current version marked."""
    return schema_service.list_versions(repo)
