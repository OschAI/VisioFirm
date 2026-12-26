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

from visiofirm.api.errors import refusals
from visiofirm.api.v1 import (
    account,
    admin,
    agent,
    analytics,
    annotations,
    assist,
    batch,
    classes,
    columns,
    comments,
    depth,
    exports,
    fields,
    image_browser,
    imports,
    incidents,
    media,
    meta,
    ocr,
    orgs,
    predictions,
    project_settings,
    projects,
    responses,
    runs,
    sample,
    scenes,
    schema,
    segment,
    sets,
    tasks,
    templates,
    tracking,
    tracks,
    uploads,
    versions,
    videos,
    webhooks,
    workflow,
)
from visiofirm.errors import (
    AdminRequired,
    AnotherAccount,
    AuthenticationFailed,
    AuthorizationFailed,
    ClassesLocked,
    Conflict,
    NotFound,
    ProjectArchived,
    TwoFactorRequired,
    UnfitName,
    ValidationFailed,
    WrongCredential,
)


def _operation_id(route: APIRoute) -> str:
    return route.name


router = APIRouter(
    prefix="/api/v1",
    generate_unique_id_function=_operation_id,
    responses=refusals(
        ValidationFailed,
        AuthenticationFailed,
        AnotherAccount,
        WrongCredential,
        AuthorizationFailed,
        AdminRequired,
        TwoFactorRequired,
        NotFound,
        Conflict,
        ProjectArchived,
        ClassesLocked,
        UnfitName,
    ),
)
router.include_router(meta.router)
router.include_router(orgs.router)
router.include_router(uploads.router)
router.include_router(tasks.router)
router.include_router(projects.router)
router.include_router(project_settings.router)
router.include_router(classes.router)
router.include_router(classes.changes)
router.include_router(imports.router)
router.include_router(exports.router)
router.include_router(sample.router)
router.include_router(fields.router)
router.include_router(schema.router)
router.include_router(responses.router)
router.include_router(runs.router)
router.include_router(columns.router)
router.include_router(templates.router)
router.include_router(analytics.router)
router.include_router(image_browser.router)
router.include_router(media.router)
router.include_router(videos.router)
router.include_router(annotations.router)
router.include_router(predictions.router)
router.include_router(tracking.router)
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
router.include_router(agent.undo_router)
router.include_router(agent.status_router)
router.include_router(agent.router)
router.include_router(account.router)
router.include_router(admin.router)
router.include_router(incidents.admin_router)
router.include_router(incidents.router)
router.include_router(webhooks.router)

__all__ = ["router"]
