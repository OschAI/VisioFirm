"""Depth maps and point clouds.

The 3D editor needs two things from the server: a depth map it can show in
place of the image, and the same map unprojected into points it can orbit.
Both are derived from the image, so both are reads as far as permissions go,
even though estimating one writes a cache entry.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Query, status
from fastapi.responses import Response

from visiofirm.api.deps import CurrentUser, Jobs, ReadableProject
from visiofirm.api.v1.media import media_url
from visiofirm.errors import NotFound, VisioFirmError
from visiofirm.inference.depth import DEFAULT_HFOV_DEGREES, DEPTH_MODELS
from visiofirm.schemas import CameraOut, DepthOut, DepthRequest, JobStatus
from visiofirm.services.jobs import JobHandle

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects/{name}", tags=["depth"])

# Enough points to read a scene, few enough for an integrated GPU. A request
# that would exceed it has its stride raised rather than being refused: a
# 12 MP photograph is an ordinary thing to annotate, and the alternative was
# a 404 the client could not act on.
MAX_POINTS = 600_000


def _depth_out(name: str, repo, record) -> DepthOut:
    from pathlib import Path

    filename = Path(repo.require_image_by_id(record.image_id).path).name
    return DepthOut(
        image=filename,
        model=record.model,
        min_depth=record.min_depth,
        max_depth=record.max_depth,
        width=record.width,
        height=record.height,
        url=media_url(repo.folder, "depth", Path(record.path).name),
    )


@router.get("/depth/models", response_model=list[str], summary="Depth models available")
async def depth_models(name: str, user: CurrentUser, repo: ReadableProject) -> list[str]:
    return list(DEPTH_MODELS)


@router.post("/images/{filename}/depth", response_model=DepthOut,
             summary="Estimate depth for one image")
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
        repo, image.path, model=body.model,
        device=None if body.device == "auto" else body.device,
        refresh=body.refresh,
    )
    return _depth_out(name, repo, record)


@router.get("/images/{filename}/depth", response_model=DepthOut,
            summary="An image's cached depth map")
async def get_depth(
    name: str, filename: str, user: CurrentUser, repo: ReadableProject
) -> DepthOut:
    image = repo.require_image(str((repo.images_dir / filename).resolve()))
    record = repo.depth_record(image.image_id)
    if record is None:
        raise NotFound("No depth map for this image yet", image=filename)
    return _depth_out(name, repo, record)


@router.get("/images/{filename}/pointcloud", summary="Depth unprojected into points")
def point_cloud(
    name: str,
    filename: str,
    user: CurrentUser,
    repo: ReadableProject,
    stride: int = Query(default=2, ge=1, le=16,
                        description="Sample every Nth pixel; 1 is every pixel."),
    hfov: float = Query(default=DEFAULT_HFOV_DEGREES, ge=10, le=170,
                        description="Assumed horizontal field of view, in degrees."),
    max_depth: float | None = Query(default=None, gt=0,
                                    description="Drop points beyond this many metres."),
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
        repo, image.path, stride=stride, hfov_degrees=hfov, max_depth=max_depth,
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


@router.get("/images/{filename}/camera", response_model=CameraOut,
            summary="The camera a point cloud assumes")
async def camera(
    name: str, filename: str, user: CurrentUser, repo: ReadableProject,
    hfov: float = Query(default=DEFAULT_HFOV_DEGREES, ge=10, le=170),
) -> CameraOut:
    from visiofirm.inference.depth import Intrinsics

    image = repo.require_image(str((repo.images_dir / filename).resolve()))
    intrinsics = Intrinsics.assumed(image.width, image.height, hfov)
    return CameraOut(fx=intrinsics.fx, fy=intrinsics.fy,
                     cx=intrinsics.cx, cy=intrinsics.cy, hfov_degrees=hfov)


@router.post("/depth", response_model=JobStatus, status_code=status.HTTP_202_ACCEPTED,
             summary="Estimate depth for the whole project")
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
                    repo, image.path, model=body.model,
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
