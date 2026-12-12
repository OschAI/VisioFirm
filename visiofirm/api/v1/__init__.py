"""VisioFirm REST API, version 1.

One authenticated, resource-shaped surface over the same services the browser
uses, so the UI, the Python SDK and curl all go through a single
implementation.  Documented at ``/api/v1/docs``.

Routers are mounted literal-paths-first: FastAPI matches in declaration order,
so ``/projects/suggest-name`` has to be registered before ``/projects/{name}``
or the catch-all swallows it.
"""

from fastapi import APIRouter

from visiofirm.api.v1 import annotations, depth, media, meta, orgs, projects, segment, uploads

router = APIRouter(prefix="/api/v1")
router.include_router(meta.router)
router.include_router(orgs.router)
router.include_router(uploads.router)
router.include_router(projects.router)
router.include_router(media.router)
router.include_router(annotations.router)
router.include_router(depth.router)
router.include_router(segment.router)

__all__ = ["router"]
