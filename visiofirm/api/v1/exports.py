"""Datasets and image files as archives: built and streamed back, or built before and downloaded."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from anyio import CapacityLimiter, to_thread
from fastapi import APIRouter
from fastapi.responses import FileResponse, Response
from starlette.types import Receive, Scope, Send

from visiofirm.api.deps import CurrentUser, ExportedProject
from visiofirm.api.errors import Documented
from visiofirm.core import scratch
from visiofirm.core.scratch import WorkingFolder
from visiofirm.schemas.exports import ExportContents, ExportRequest, ExportScope
from visiofirm.schemas.images import DeleteImagesRequest
from visiofirm.services import kept_exports
from visiofirm.services.exports.archive import headers_of
from visiofirm.services.exports.building import build_export
from visiofirm.services.exports.selection import contents_of

router = APIRouter(prefix="/projects/{name}")
_ZIP: Documented = {200: {"content": {"application/zip": {}}}}

# Building one takes minutes, more while an object storage hangs: never in the threads that answer others.
_BUILDING = CapacityLimiter(8)


class _FromFolder(FileResponse):
    """An archive in a working folder, which goes once it is sent or the client has gone."""

    folder: WorkingFolder

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.folder.close()


async def _built(build: Callable[[Path], Path]) -> FileResponse:
    """The archive ``build`` writes into a folder of its own."""
    folders: list[WorkingFolder] = []

    def work() -> tuple[Path, dict[str, str]]:
        scratch.sweep()
        folders.append(WorkingFolder())
        archive = build(folders[0].path)
        return archive, headers_of(archive)

    try:
        archive, headers = await to_thread.run_sync(work, limiter=_BUILDING)
        answer = _FromFolder(archive, media_type="application/zip", filename=archive.name, headers=headers)
    except BaseException:  # a request that is cancelled too: the thread has ended by then
        for folder in folders:
            folder.close()
        raise
    answer.folder = folders[0]
    return answer


@router.post(
    "/exports", tags=["projects"], summary="Export annotations", response_class=Response, responses=_ZIP
)
async def export_project(
    name: str, body: ExportRequest, user: CurrentUser, repo: ExportedProject
) -> FileResponse:
    """Build the dataset archive and stream it back.

    It has the annotated images, and those approved or done with nothing on them; with ``unannotated`` the others
    too. The header ``X-Export-Contents`` is their number, as ``/exports/contents`` gives it beforehand.

    When files of the project are gone, ``missing_files.txt`` in the archive names them, and the header
    ``X-Missing-Files`` is their ``count`` and the first ``names``, as JSON.
    """
    return await _built(lambda folder: build_export(repo, body, folder))


@router.post(
    "/exports/contents",
    tags=["projects"],
    response_model=ExportContents,
    summary="What an export would hold",
)
def export_contents(name: str, body: ExportScope, user: CurrentUser, repo: ExportedProject) -> ExportContents:
    """How many images an export has, and how many are left out as nobody annotated them. Nothing is built."""
    return contents_of(repo, body)


@router.get(
    "/exports/{token}/{filename}",
    tags=["projects"],
    summary="Download an export built earlier",
    response_class=Response,
    responses=_ZIP,
)
def download_export(
    name: str, token: str, filename: str, user: CurrentUser, repo: ExportedProject
) -> FileResponse:
    """The archive the ``export_dataset`` tool or a bulk export built, for a day after;
    for anyone who may export the project."""
    archive = kept_exports.find(repo, token, filename)
    return FileResponse(
        archive, media_type="application/zip", filename=archive.name, headers=headers_of(archive)
    )


@router.post(
    "/images/archive",
    tags=["media"],
    summary="Download images as a zip",
    response_class=Response,
    responses=_ZIP,
)
async def archive_images(
    name: str,
    body: DeleteImagesRequest,
    user: CurrentUser,
    repo: ExportedProject,
) -> FileResponse:
    """The selected images' files. Those that are gone are named as in an export of the annotations."""
    from visiofirm.imagedownloader import VFImageDownloader

    return await _built(
        lambda folder: Path(VFImageDownloader(repo, str(folder), selected_images=body.images).download()),
    )
