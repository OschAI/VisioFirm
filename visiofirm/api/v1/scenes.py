"""3D scenes: their converted data, and boxes fitted to their points.

Everything here but converting and levelling is a read, as the depth
endpoints are: the data is derived from the uploaded file, and a fitted box
is a measurement that only becomes an annotation when it is saved through the
annotations endpoint. Points and boxes are in the file's own frame; the
fitting happens in the levelled frame (see ``visiofirm.services.scenes``).
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Request, status
from fastapi.responses import FileResponse, Response

from visiofirm.api.deps import CurrentUser, Jobs, Projects, ReadableProject
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import ImageRecord
from visiofirm.schemas.annotations import Box3DIn
from visiofirm.schemas.base import JobStatus
from visiofirm.schemas.scenes import SceneConvert, SceneOut, ScenePoint, SceneUpIn
from visiofirm.services.jobs import JobBackend
from visiofirm.services.scenes import converting, fitting, stored, support

router = APIRouter(prefix="/projects/{name}/scenes", tags=["scenes"])

DATA_MAX_AGE = 365 * 24 * 3600


def _data_url(repo: ProjectRepository, filename: str, converted: Path) -> str:
    # The file's time is in the URL, so a scene converted again is never
    # served from a browser's year-long cache of the old one.
    version = converted.stat().st_mtime_ns
    return f"/api/v1/projects/{quote(repo.folder)}/scenes/{quote(filename)}/data?v={version}"


def scene_out(repo: ProjectRepository, image: ImageRecord, jobs: JobBackend) -> SceneOut:
    """What the viewer needs to know before it asks for a scene's data."""
    name = Path(image.path).name
    converted = stored.converted_path(repo, image.image_id)
    failed = stored.failure_path(repo, image.image_id)
    exists = converted.is_file()
    current = exists and stored.is_current(converted)
    job = jobs.find(converting.job_key(repo, image.image_id))
    if exists and not current and (job is None or job.state.is_final) and not failed.is_file():
        # Converted by an older VisioFirm: converted again from the upload, as on import.
        job = converting.schedule(jobs, repo, image.image_id)
    running = job.status() if job is not None and not job.state.is_final else None
    if running is not None or not current:
        error = failed.read_text(encoding="utf-8") if failed.is_file() and running is None else None
        return SceneOut(scene=name, ready=False, error=error, job=running)
    header = stored.read_header(converted)
    return SceneOut(
        scene=name,
        ready=True,
        points=header.points,
        preview_points=header.preview_points,
        faces=header.faces,
        colour=header.has_colour,
        intensity=header.has_intensity,
        bounds_min=list(header.bounds_min),
        bounds_max=list(header.bounds_max),
        up_axis=header.up_axis,
        origin=list(header.origin),
        rotation=list(header.rotation),
        data_url=_data_url(repo, name, converted),
        bytes=header.size,
    )


@router.get("/{filename}", response_model=SceneOut, summary="A scene's state and contents")
def get_scene(name: str, filename: str, user: CurrentUser, repo: ReadableProject, jobs: Jobs) -> SceneOut:
    """Ready, still converting (with the job's progress), or failed (with why)."""
    return scene_out(repo, support.require_scene(repo, filename), jobs)


@router.get(
    "/{filename}/data",
    summary="A converted scene, as the viewer streams it",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def scene_data(
    name: str, filename: str, request: Request, user: CurrentUser, repo: ReadableProject
) -> Response:
    """The packed scene: a 112-byte header, the preview level, the rest, the triangles.

    Layout in ``visiofirm.services.scenes``. The length is known up front, so
    the browser can show how much of it has arrived.
    """
    converted = stored.converted_path(repo, support.require_scene(repo, filename).image_id)
    stored.read_header(converted)  # a 404 that says why, rather than FileResponse's bare one
    stat = converted.stat()
    etag = f'"{stat.st_mtime_ns}-{stat.st_size}"'
    headers = {"ETag": etag, "Cache-Control": f"private, max-age={DATA_MAX_AGE}, immutable"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return FileResponse(converted, media_type="application/octet-stream", headers=headers)


@router.post(
    "/{filename}/convert",
    response_model=JobStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Convert a scene again",
)
def convert_scene(
    name: str, filename: str, body: SceneConvert, user: CurrentUser, repo: Projects, jobs: Jobs
) -> JobStatus:
    """Retry a conversion that failed or never ran. Boxes stay: they are in the file's frame."""
    image = support.require_scene(repo, filename)
    return converting.schedule(jobs, repo, image.image_id, body.up_axis).status()


@router.post("/{filename}/up", response_model=SceneOut, summary="Level a scene's view on another up")
def set_up(
    name: str, filename: str, body: SceneUpIn, user: CurrentUser, repo: Projects, jobs: Jobs
) -> SceneOut:
    """Take another file axis as up, read it off the scan again, or flip it.

    Only the view changes: the points and every box keep their coordinates.
    """
    image = support.require_scene(repo, filename)
    converting.set_up(repo, image.image_id, body.up)
    return scene_out(repo, image, jobs)


@router.post("/{filename}/click-box", response_model=Box3DIn, summary="One click: the box round an object")
def click_box(
    name: str, filename: str, body: ScenePoint, user: CurrentUser, repo: ReadableProject
) -> Box3DIn:
    """The floor or table under the click is set aside, the points joined to it
    are the object, and the box is fitted to them. ``def``: it is numpy and scipy."""
    _, header, positions = converting.scene_points(repo, filename)
    found = fitting.click_in_scene(header, positions, header.level_point(body.point))
    return Box3DIn.from_domain(header.file_box(found))


@router.post("/{filename}/fit-box", response_model=Box3DIn, summary="Fit a box to the points inside it")
def fit_box(name: str, filename: str, body: Box3DIn, user: CurrentUser, repo: ReadableProject) -> Box3DIn:
    """Shrink or grow a box to the points within it, keeping its orientation."""
    _, header, positions = converting.scene_points(repo, filename)
    fitted = fitting.fit_in_scene(header, positions, header.level_box(body.to_domain()))
    return Box3DIn.from_domain(header.file_box(fitted))
