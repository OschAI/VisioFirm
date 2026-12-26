"""Depth maps and point clouds.

The 3D editor needs two things from the server: a depth map it can show in
place of the image, and the same map unprojected into points it can orbit.
Whoever may look at the project may look at the depth it has. Estimating stores
the result, and so asks for the right to write.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Query, status
from fastapi.responses import Response

from visiofirm.api.deps import CurrentUser, Jobs, Picture, Projects, ReadableProject
from visiofirm.api.v1.media import media_url
from visiofirm.core.pictures import is_picture
from visiofirm.db.records import DepthRecord
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import BBox
from visiofirm.errors import NotFound
from visiofirm.inference.depth import Intrinsics
from visiofirm.schemas.annotations import Box3DIn
from visiofirm.schemas.base import JobStatus
from visiofirm.schemas.scenes import CameraOut, DepthModelOut, DepthOut, DepthRequest, LiftRequest
from visiofirm.services import server_info
from visiofirm.services.depth.clouds import cloud_for_image, pack
from visiofirm.services.depth.colours import preview_png
from visiofirm.services.depth.lifting import lift_mask, lift_rect
from visiofirm.services.depth.maps import (
    estimate_for_image,
    estimate_project,
    intrinsics_for_image,
    load_cached,
    stored_intrinsics,
)

router = APIRouter(prefix="/projects/{name}", tags=["depth"])

# Enough points to read a scene, few enough for an integrated GPU. A request
# that would exceed it has its stride raised rather than being refused: a
# 12 MP photograph is an ordinary thing to annotate, and the alternative was
# a 404 the client could not act on.
MAX_POINTS = 600_000


def _camera_out(intrinsics: Intrinsics, *, inferred: bool, has_depth: bool) -> CameraOut:
    return CameraOut(
        fx=intrinsics.fx,
        fy=intrinsics.fy,
        cx=intrinsics.cx,
        cy=intrinsics.cy,
        hfov_degrees=intrinsics.hfov_degrees,
        inferred=inferred,
        has_depth=has_depth,
    )


def _depth_out(name: str, repo: ProjectRepository, record: DepthRecord) -> DepthOut:
    filename = Path(repo.images.get(record.image_id).path).name
    inferred = stored_intrinsics(record)
    return DepthOut(
        image=filename,
        model=record.model,
        min_depth=record.min_depth,
        max_depth=record.max_depth,
        width=record.width,
        height=record.height,
        url=media_url(repo.folder, "depth", Path(record.path).name),
        preview_url=(
            f"/api/v1/projects/{quote(name)}/images/{quote(filename)}/depth/preview?v={quote(record.model)}"
        ),
        camera=_camera_out(inferred, inferred=True, has_depth=True) if inferred else None,
    )


@router.get("/depth/models", response_model=list[DepthModelOut], summary="Depth models available")
def depth_models(name: str, user: CurrentUser, repo: ReadableProject) -> list[DepthModelOut]:
    """The catalogue, best first."""
    return server_info.depth_models()


@router.post("/images/{filename}/depth", response_model=DepthOut, summary="Estimate depth for one image")
def estimate_depth(
    name: str, filename: str, body: DepthRequest, user: CurrentUser, repo: ReadableProject, image: Picture
) -> DepthOut:
    """Estimate, or return what is cached.

    Synchronous and `def`, not `async def`: the model takes a second or two,
    and Starlette runs a sync handler in its threadpool rather than stalling
    the event loop for every other request.

    Returning what is cached is a read, despite the POST. Estimating stores the
    map, and needs the right to write.
    """
    _, record = estimate_for_image(
        repo,
        image.path,
        model=body.model,
        device=body.device,
        refresh=body.refresh,
    )
    return _depth_out(name, repo, record)


@router.get("/images/{filename}/depth", response_model=DepthOut, summary="An image's cached depth map")
def get_depth(name: str, filename: str, user: CurrentUser, repo: ReadableProject) -> DepthOut:
    image = repo.images.named(filename)
    record = repo.depth.get(image.image_id)
    if record is None:
        raise NotFound("No depth map for this image yet", image=filename)
    return _depth_out(name, repo, record)


@router.post("/images/{filename}/box3d", response_model=Box3DIn, summary="Stand a 3D box in a 2D rectangle")
def lift_box(
    name: str, filename: str, body: LiftRequest, user: CurrentUser, repo: ReadableProject, image: Picture
) -> Box3DIn:
    """Turn a rectangle drawn on the photograph into a metric 3D box.

    Synchronous and `def`, like the depth estimate it leans on: the work is
    numpy over a cached array, and Starlette runs a sync handler in its
    threadpool rather than stalling the event loop.

    A read where the image has a depth map: it measures, and stores no
    annotation. Without one the map is estimated and stored, which needs the
    right to write.
    """
    if body.polygon is not None:
        box = lift_mask(
            repo,
            image.path,
            body.polygon,
            model=body.model,
            device=body.device,
        )
        return Box3DIn(**box.as_values())
    box = lift_rect(
        repo,
        image.path,
        BBox(x=body.x, y=body.y, width=body.width, height=body.height),
        model=body.model,
        device=body.device,
    )
    return Box3DIn(**box.as_values())


@router.get(
    "/images/{filename}/depth/preview",
    summary="The depth map as a colour image",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}},
)
def depth_preview(name: str, filename: str, user: CurrentUser, repo: ReadableProject) -> Response:
    """The Depth view's image.

    The stored map is a 16-bit PNG, which a browser renders as a flat grey
    smear: the sky and the near kerb come out nearly the same shade because
    the range is linear in metres and most of it is spent on the far field.
    This serves the same data inverse-scaled and colour-mapped, with the
    pixels the model could not judge painted flat rather than coloured as if
    it had.
    """
    image = repo.images.named(filename)
    record = repo.depth.get(image.image_id)
    if record is None:
        raise NotFound("No depth map for this image yet", image=filename)
    depth = load_cached(record)
    if depth is None:
        raise NotFound("The depth map has gone from disk", image=filename)
    return Response(
        content=preview_png(depth),
        media_type="image/png",
        # Derived from a cached map that only changes when depth is re-run,
        # and the URL carries the model, so this can be held for a while.
        headers={"Cache-Control": "private, max-age=600"},
    )


@router.get(
    "/images/{filename}/pointcloud",
    summary="Depth unprojected into points",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def point_cloud(
    name: str,
    filename: str,
    user: CurrentUser,
    repo: ReadableProject,
    stride: int = Query(default=2, ge=1, le=16, description="Sample every Nth pixel; 1 is every pixel."),
    hfov: float | None = Query(
        default=None,
        ge=10,
        le=170,
        description="Override the field of view instead of using the camera the depth backend inferred.",
    ),
    max_depth: float | None = Query(default=None, gt=0, description="Drop points beyond this many metres."),
) -> Response:
    """A packed binary cloud: a 64-byte header, then positions, then colours.

    The header holds the camera and the turn that stands the view on the floor
    seen in the photograph (the camera's own down when there is none); the
    points stay in the camera frame the boxes are stored in.

    Binary rather than JSON because 250 000 points is 3 MB packed and roughly
    25 MB as text, and the browser can hand the bytes straight to a
    ``Float32Array``. An image without a depth map gets one, which needs the
    right to write.
    """
    image = repo.images.named(filename)
    stride = _stride_within_budget(image.width, image.height, stride)
    cloud = cloud_for_image(
        repo,
        image.path,
        stride=stride,
        hfov_degrees=hfov,
        max_depth=max_depth,
    )
    return Response(
        content=pack(cloud),
        media_type="application/octet-stream",
        headers={
            "Cache-Control": "private, max-age=300",
            "X-Point-Count": str(len(cloud)),
            # The client asked for a stride; tell it which one it got.
            "X-Point-Stride": str(stride),
        },
    )


def _stride_within_budget(width: int, height: int, wanted: int) -> int:
    """The smallest stride at or above ``wanted`` that stays under the budget.

    Computed before the cloud is built, so an oversized request never
    materialises a hundred megabytes of arrays on its way to being refused.
    """
    stride = max(1, wanted)
    while stride < 64 and -(-width // stride) * -(-height // stride) > MAX_POINTS:
        stride += 1
    return stride


@router.get(
    "/images/{filename}/camera",
    response_model=CameraOut,
    summary="The camera a point cloud is unprojected with",
)
def camera(
    name: str,
    filename: str,
    user: CurrentUser,
    repo: ReadableProject,
    hfov: float | None = Query(
        default=None, ge=10, le=170, description="Override the inferred field of view."
    ),
) -> CameraOut:
    """What the cloud was built with: the inferred camera, or an assumed one.

    `inferred` tells the viewer which it got, so it can show the field-of-view
    control only when there is nothing better to use.
    """
    image = repo.images.named(filename)
    record = repo.depth.get(image.image_id)
    inferred = stored_intrinsics(record) is not None if record else False
    intrinsics = intrinsics_for_image(
        repo,
        image.image_id,
        image.width,
        image.height,
        hfov_degrees=hfov,
    )
    # Without its file the depth would be estimated again.
    has_depth = record is not None and is_picture(record.path)
    return _camera_out(intrinsics, inferred=inferred and hfov is None, has_depth=has_depth)


@router.post(
    "/depth",
    response_model=JobStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Estimate depth for the whole project",
)
def estimate_all(name: str, body: DepthRequest, user: CurrentUser, repo: Projects, jobs: Jobs) -> JobStatus:
    """Run the depth pass over every image that does not have one yet."""
    job = estimate_project(jobs, repo, model=body.model, device=body.device, refresh=body.refresh)
    return job.status()
