"""Depth maps and point clouds.

The 3D editor needs two things from the server: a depth map it can show in
place of the image, and the same map unprojected into points it can orbit.
Both are derived from the image, so both are reads as far as permissions go,
even though estimating one writes a cache entry.
"""

from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Query, status
from fastapi.responses import Response

from visiofirm.api.deps import CurrentUser, Jobs, ReadableProject
from visiofirm.api.v1.media import media_url
from visiofirm.errors import NotFound, VisioFirmError
from visiofirm.inference.depth import DEFAULT_MODEL, DEPTH_MODELS
from visiofirm.schemas import (
    Box3DIn,
    CameraOut,
    DepthModelOut,
    DepthOut,
    DepthRequest,
    JobStatus,
    LiftRequest,
)
from visiofirm.services.jobs import JobHandle

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects/{name}", tags=["depth"])

# Enough points to read a scene, few enough for an integrated GPU. A request
# that would exceed it has its stride raised rather than being refused: a
# 12 MP photograph is an ordinary thing to annotate, and the alternative was
# a 404 the client could not act on.
MAX_POINTS = 600_000


def _camera_out(intrinsics, *, inferred: bool) -> CameraOut:
    return CameraOut(
        fx=intrinsics.fx,
        fy=intrinsics.fy,
        cx=intrinsics.cx,
        cy=intrinsics.cy,
        hfov_degrees=intrinsics.hfov_degrees,
        inferred=inferred,
    )


def _depth_out(name: str, repo, record) -> DepthOut:
    from visiofirm.services.depth import stored_intrinsics

    filename = Path(repo.require_image_by_id(record.image_id).path).name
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
        camera=_camera_out(inferred, inferred=True) if inferred else None,
    )


@router.get("/depth/models", response_model=list[DepthModelOut], summary="Depth models available")
async def depth_models(name: str, user: CurrentUser, repo: ReadableProject) -> list[DepthModelOut]:
    """The catalogue, best first.

    The client needs more than the names: whether a model infers the camera
    decides whether the field-of-view control is worth showing at all.
    """
    return [
        DepthModelOut(
            name=spec.name,
            label=spec.label,
            backend=spec.backend,
            parameters_m=spec.parameters_m,
            predicts_intrinsics=spec.predicts_intrinsics,
            note=spec.note,
            default=spec.name == DEFAULT_MODEL,
        )
        for spec in DEPTH_MODELS
    ]


@router.post("/images/{filename}/depth", response_model=DepthOut, summary="Estimate depth for one image")
def estimate_depth(
    name: str, filename: str, body: DepthRequest, user: CurrentUser, repo: ReadableProject
) -> DepthOut:
    """Estimate, or return what is cached.

    Synchronous and `def`, not `async def`: the model takes a second or two,
    and Starlette runs a sync handler in its threadpool rather than stalling
    the event loop for every other request.

    A read despite the POST and despite writing a cache entry. Depth is
    derived from the image the way a thumbnail is -- it adds no annotation and
    changes no data -- so a viewer who may look at the photograph may look at
    its depth. The POST is only because it carries a body.
    """
    from visiofirm.services.depth import estimate_for_image

    image = repo.require_image(str((repo.images_dir / filename).resolve()))
    _, record = estimate_for_image(
        repo,
        image.path,
        model=body.model,
        device=None if body.device == "auto" else body.device,
        refresh=body.refresh,
    )
    return _depth_out(name, repo, record)


@router.get("/images/{filename}/depth", response_model=DepthOut, summary="An image's cached depth map")
async def get_depth(name: str, filename: str, user: CurrentUser, repo: ReadableProject) -> DepthOut:
    image = repo.require_image(str((repo.images_dir / filename).resolve()))
    record = repo.depth_record(image.image_id)
    if record is None:
        raise NotFound("No depth map for this image yet", image=filename)
    return _depth_out(name, repo, record)


@router.post("/images/{filename}/box3d", response_model=Box3DIn, summary="Stand a 3D box in a 2D rectangle")
def lift_box(
    name: str, filename: str, body: LiftRequest, user: CurrentUser, repo: ReadableProject
) -> Box3DIn:
    """Turn a rectangle drawn on the photograph into a metric 3D box.

    Synchronous and `def`, like the depth estimate it leans on: the work is
    numpy over a cached array, and Starlette runs a sync handler in its
    threadpool rather than stalling the event loop.

    A read, for the same reason the depth endpoints are: it derives a
    measurement from the image and stores no annotation. Saving the box is a
    separate, authenticated write through the annotations endpoint.
    """
    from visiofirm.domain import BBox
    from visiofirm.services.depth import lift_mask, lift_rect

    image = repo.require_image(str((repo.images_dir / filename).resolve()))
    if body.polygon is not None:
        box = lift_mask(
            repo,
            image.path,
            body.polygon,
            model=body.model,
            device=None if body.device == "auto" else body.device,
        )
        return Box3DIn(**box.as_values())
    box = lift_rect(
        repo,
        image.path,
        BBox(x=body.x, y=body.y, width=body.width, height=body.height),
        model=body.model,
        device=None if body.device == "auto" else body.device,
    )
    return Box3DIn(**box.as_values())


@router.get("/images/{filename}/depth/preview", summary="The depth map as a colour image")
def depth_preview(name: str, filename: str, user: CurrentUser, repo: ReadableProject) -> Response:
    """The Depth view's image.

    The stored map is a 16-bit PNG, which a browser renders as a flat grey
    smear: the sky and the near kerb come out nearly the same shade because
    the range is linear in metres and most of it is spent on the far field.
    This serves the same data inverse-scaled and colour-mapped, with the
    pixels the model could not judge painted flat rather than coloured as if
    it had.
    """
    from visiofirm.services.depth import load_cached, preview_png

    image = repo.require_image(str((repo.images_dir / filename).resolve()))
    record = repo.depth_record(image.image_id)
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


@router.get("/images/{filename}/pointcloud", summary="Depth unprojected into points")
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
    """A packed binary cloud: a 32-byte header, then positions, then colours.

    Binary rather than JSON because 250 000 points is 3 MB packed and roughly
    25 MB as text, and the browser can hand the bytes straight to a
    ``Float32Array``.
    """
    from visiofirm.services.depth import cloud_for_image, pack

    image = repo.require_image(str((repo.images_dir / filename).resolve()))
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
async def camera(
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
    from visiofirm.services.depth import intrinsics_for_image, stored_intrinsics

    image = repo.require_image(str((repo.images_dir / filename).resolve()))
    record = repo.depth_record(image.image_id)
    inferred = stored_intrinsics(record) is not None if record else False
    intrinsics = intrinsics_for_image(
        repo,
        image.image_id,
        image.width,
        image.height,
        hfov_degrees=hfov,
    )
    return _camera_out(intrinsics, inferred=inferred and hfov is None)


@router.post(
    "/depth",
    response_model=JobStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Estimate depth for the whole project",
)
async def estimate_all(
    name: str, body: DepthRequest, user: CurrentUser, repo: ReadableProject, jobs: Jobs
) -> JobStatus:
    """Run the depth pass over every image that does not have one yet."""
    from visiofirm.services.depth import estimate_for_image

    pending = repo.images() if body.refresh else repo.images_without_depth()

    def work(handle: JobHandle) -> dict[str, int]:
        estimated = failed = 0
        for index, image in enumerate(pending):
            handle.raise_if_cancelled()
            handle.progress(100.0 * index / max(1, len(pending)), Path(image.path).name)
            try:
                estimate_for_image(
                    repo,
                    image.path,
                    model=body.model,
                    device=None if body.device == "auto" else body.device,
                    refresh=body.refresh,
                )
                estimated += 1
            except VisioFirmError as exc:
                # One unreadable image should not abandon the other thousand.
                logger.warning("Depth failed for %s: %s", image.path, exc.detail)
                failed += 1
        return {"estimated": estimated, "failed": failed}

    job = jobs.submit("depth", f"depth:{name}", work)
    return JobStatus(**job.snapshot())
