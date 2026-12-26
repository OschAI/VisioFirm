"""One-click segmentation, answered on the server.

See :mod:`visiofirm.services.click_segment` for why it runs here rather than
in the browser, and for when its model is in memory.

Reads as far as permissions go, like the depth endpoints: a click derives a
mask from the image and stores nothing, except the depth map that a 3D box
needs and the image lacks, which asks for write. Keeping the result is a
separate, authenticated write through the annotations endpoint.
"""

from __future__ import annotations

import cv2
import numpy as np
from fastapi import APIRouter, status

from visiofirm.accounts.user import User
from visiofirm.api.deps import CurrentUser, Picture, ReadableProject
from visiofirm.errors import NothingThere, ValidationFailed
from visiofirm.schemas.annotations import Box3DIn, MaskIn
from visiofirm.schemas.segment import SegmentClient, SegmentOut, SegmentRequest
from visiofirm.services import semantic
from visiofirm.services.click_segment import NOTHING_FOUND, SEGMENTER
from visiofirm.services.depth.lifting import lift_object
from visiofirm.services.outlines import mask_to_polygon

router = APIRouter(tags=["segment"])


def _client(body: SegmentClient, user: User) -> str:
    """The editor's id, or one per account for a stateless caller.

    A script or an agent sends no heartbeat; the click itself counts as one,
    so the model stays loaded for ``STALE_AFTER`` seconds after its last call.
    """
    return body.client or f"api-{user.id}"


@router.post(
    "/projects/{name}/images/{filename}/segment",
    response_model=SegmentOut,
    summary="Segment the object under a click",
)
def segment(
    name: str, filename: str, body: SegmentRequest, user: CurrentUser, repo: ReadableProject, image: Picture
) -> SegmentOut:
    """The object at the clicked points, as an outline and its bounds, and
    with ``mask`` as its pixels too.

    The first click on an image encodes it (tens of milliseconds on a GPU,
    about a second on a CPU); later clicks on the same image reuse that.
    With ``box3d`` the mask is also lifted into a metric 3D box, using the
    image's depth map; an image without one gets it, which needs the right
    to write.

    Synchronous and ``def``: the work is GPU-bound, and Starlette runs a sync
    handler in its threadpool rather than stalling the event loop.
    """
    if len(body.labels) != len(body.points):
        raise ValidationFailed("Give one label per point", points=len(body.points), labels=len(body.labels))

    found = SEGMENTER.click(
        image.path,
        _client(body, user),
        list(body.points),
        list(body.labels),
        body.box,
        whole_object=body.whole_object or body.box3d,
    )
    polygon = mask_to_polygon(found.mask)
    if polygon is None:
        raise NothingThere(NOTHING_FOUND)
    # The mask's pixels, not the outline through their centres: one wider.
    x, y, width, height = cv2.boundingRect(found.mask.astype(np.uint8))
    box3d = (
        Box3DIn.from_domain(lift_object(repo, image.path, found.mask, model=body.model))
        if body.box3d
        else None
    )
    return SegmentOut(
        polygon=list(zip(polygon.points[0::2], polygon.points[1::2], strict=True)),
        x=x,
        y=y,
        width=width,
        height=height,
        score=found.score,
        backend=found.backend,
        box3d=box3d,
        mask=MaskIn.from_domain(semantic.encode(found.mask)) if body.mask else None,
    )


@router.post(
    "/projects/{name}/images/{filename}/segment/prepare",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Load the click model and encode an image ahead of a click",
)
def prepare(name: str, filename: str, body: SegmentClient, user: CurrentUser, image: Picture) -> None:
    """Sent when the annotator picks the one-click tool or moves to another
    image with it, so the first click does not also pay for loading the model."""
    SEGMENTER.prepare(image.path, _client(body, user))


@router.post(
    "/segment/heartbeat",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Keep the click model loaded while an editor is open",
)
def heartbeat(body: SegmentClient, user: CurrentUser) -> None:
    SEGMENTER.heartbeat(_client(body, user))


@router.post(
    "/segment/release",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="An editor closed; drop the click model if no other is open",
)
def release(body: SegmentClient, user: CurrentUser) -> None:
    SEGMENTER.release(_client(body, user))
