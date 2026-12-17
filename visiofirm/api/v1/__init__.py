"""VisioFirm REST API, version 1.

One authenticated, resource-shaped surface over the same services the browser
uses, so the UI, the Python SDK and curl all go through a single
implementation.  Documented at ``/api/v1/docs``.

Routers are mounted literal-paths-first: FastAPI matches in declaration order,
so ``/projects/suggest-name`` has to be registered before ``/projects/{name}``
or the catch-all swallows it.

Each operation's id is its function's name (``list_images``), so generated
clients get readable method names; and every route documents the error
envelope for the refusals any route can give.
"""

from fastapi import APIRouter
from fastapi.routing import APIRoute

from visiofirm.api.v1 import (
    account,
    admin,
    agent,
    analytics,
    annotations,
    assist,
    batch,
    columns,
    comments,
    depth,
    fields,
    incidents,
    media,
    meta,
    ocr,
    orgs,
    projects,
    responses,
    runs,
    scenes,
    schema,
    segment,
    sets,
    tasks,
    templates,
    tracks,
    uploads,
    versions,
    webhooks,
    workflow,
)
from visiofirm.errors import (
    AdminRequired,
    AuthenticationFailed,
    AuthorizationFailed,
    Conflict,
    NotFound,
    ProjectArchived,
    TwoFactorRequired,
    ValidationFailed,
    VisioFirmError,
)
from visiofirm.schemas import ErrorResponse


def _refusal(*errors: type[VisioFirmError]) -> dict[str, object]:
    codes = ", ".join(f"`{error.code}`" for error in errors)
    return {"model": ErrorResponse, "description": f"Refused; `error` is {codes}."}


def _operation_id(route: APIRoute) -> str:
    return route.name


router = APIRouter(
    prefix="/api/v1",
    generate_unique_id_function=_operation_id,
    responses={
        400: _refusal(ValidationFailed),
        401: _refusal(AuthenticationFailed),
        403: _refusal(AuthorizationFailed, AdminRequired, TwoFactorRequired),
        404: _refusal(NotFound),
        409: _refusal(Conflict, ProjectArchived),
        422: _refusal(ValidationFailed),
    },
)
router.include_router(meta.router)
router.include_router(orgs.router)
router.include_router(uploads.router)
router.include_router(tasks.router)
router.include_router(projects.router)
router.include_router(fields.router)
router.include_router(schema.router)
router.include_router(responses.router)
router.include_router(runs.router)
router.include_router(columns.router)
router.include_router(templates.router)
router.include_router(analytics.router)
router.include_router(media.router)
router.include_router(annotations.router)
router.include_router(ocr.router)
router.include_router(tracks.router)
router.include_router(batch.router)
router.include_router(sets.router)
router.include_router(comments.router)
router.include_router(workflow.router)
router.include_router(depth.router)
router.include_router(scenes.router)
router.include_router(segment.router)
router.include_router(assist.router)
router.include_router(versions.router)
router.include_router(agent.status_router)
router.include_router(agent.router)
router.include_router(account.router)
router.include_router(admin.router)
router.include_router(incidents.admin_router)
router.include_router(incidents.router)
router.include_router(webhooks.router)

__all__ = ["router"]
