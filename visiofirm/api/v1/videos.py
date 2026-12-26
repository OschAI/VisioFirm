"""Videos: their frames, and what is annotated on them."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Annotated

from anyio import CapacityLimiter
from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi import Path as InPath
from fastapi.concurrency import run_in_threadpool

from visiofirm.api.deps import CurrentUser, Projects, TaskProject
from visiofirm.api.errors import refusals
from visiofirm.api.filters import check_filters
from visiofirm.api.v1.media import media_url
from visiofirm.domain import Annotation, VideoRecord
from visiofirm.domain.annotations import Cell
from visiofirm.errors import NotFound, PreconditionFailed
from visiofirm.schemas.annotations import AnnotationOut, AnnotationSave, FrameAnnotations, SaveResult
from visiofirm.schemas.images import FrameOut, VideoOut
from visiofirm.schemas.tracks import MAX_SAVED_FRAMES, VideoSave, VideoSaved
from visiofirm.services.annotating import parsing, saving, saving_many
from visiofirm.services.etags import EMPTY, etag_of_rows
from visiofirm.services.media.frame_image import extract_frame_image
from visiofirm.services.media.frame_times import Clip, clip_of, page_times

router = APIRouter(prefix="/projects/{name}", dependencies=[Depends(check_filters)])

# Pictures of frames decoded at once: each has its own decoder, with the memory for some pictures. More wait, but no thread does.
_decoding = CapacityLimiter(4)


@router.get("/videos", response_model=list[VideoOut], summary="List videos", tags=["media"])
def list_videos(name: str, user: CurrentUser, repo: Projects) -> list[VideoOut]:
    return [
        VideoOut(
            id=v.video_id,
            name=v.name,
            url=media_url(repo.folder, "videos", Path(v.path).name),
            duration=v.duration,
            fps=v.fps,
            frame_count=v.frame_count,
            width=v.width,
            height=v.height,
            empty_frame_etag=EMPTY,
            frames_at_once=MAX_SAVED_FRAMES,
        )
        for v in repo.videos.all()
    ]


@router.get(
    "/videos/{video_id}/frames",
    response_model=list[FrameOut],
    summary="List registered frames",
    tags=["media"],
)
def list_frames(name: str, video_id: int, user: CurrentUser, repo: Projects) -> list[FrameOut]:
    """Go to a frame by its ``seek_to``, not by its number and the ``fps``: the rate of many phone recordings varies."""
    video = repo.videos.get(video_id)
    known = page_times(repo, video)
    frames = repo.videos.frames(video_id)
    reviewed = repo.images.reviewed_among([f.image_id for f in frames])
    return [
        FrameOut(
            frame_number=f.frame_number,
            timestamp=known.times.start(f.frame_number),
            seek_to=known.times.seek_to(f.frame_number, known.in_file),
            subsampled=f.subsampled,
            reviewed=f.image_id in reviewed,
            beginning_is_damaged=known.beginning_is_damaged,
        )
        for f in frames
    ]


@router.get(
    "/videos/{video_id}/frames/{frame_number}/picture",
    summary="The picture of a frame, as a JPEG",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}},
    tags=["media"],
)
async def frame_picture(
    name: str,
    video_id: int,
    frame_number: Annotated[int, InPath(ge=0)],
    request: Request,
    user: CurrentUser,
    repo: Projects,
) -> Response:
    """The one that is tracked and exported, for a browser that shows another or none.
    A frame whose picture is damaged, or that comes after the last one in the file, answers 400."""

    def find() -> tuple[VideoRecord, Clip, str]:
        video = repo.videos.get(video_id)
        if frame_number >= video.frame_count:
            raise NotFound("The video has no such frame", video_id=video_id)
        try:
            clip = clip_of(repo, video)
            file = Path(clip.path).stat()
        except FileNotFoundError:
            raise NotFound("The video's file is missing", video_id=video_id) from None
        return video, clip, f'"{frame_number}-{file.st_mtime_ns}-{file.st_size}"'

    video, clip, etag = await run_in_threadpool(find)
    # Kept by the browser, which asks each time whether it may still show it.
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    async with _decoding:
        if await request.is_disconnected():  # gone to another frame meanwhile
            return Response(status_code=204)
        # Nobody should draw on one that shows parts of others.
        image = await run_in_threadpool(
            extract_frame_image, clip, frame_number, video.width, video.height, torn_too=False
        )
    return Response(image.getvalue(), media_type="image/jpeg", headers=headers)


@router.get(
    "/videos/{video_id}/annotations",
    response_model=dict[int, FrameAnnotations],
    summary="Every annotation of a video, by frame",
    tags=["annotations"],
)
def video_annotations(
    name: str, video_id: int, user: CurrentUser, repo: TaskProject
) -> dict[int, FrameAnnotations]:
    """Each frame's ``etag`` fingerprints what is on it; send it back as ``If-Match`` when you save the frame.
    A frame that is not listed has nothing on it: its tag is the video's ``empty_frame_etag``."""
    repo.videos.get(video_id)
    return {frame: _on_frame(rows) for frame, rows in repo.videos.rows(video_id).items()}


def _on_frame(rows: Sequence[Mapping[str, Cell]]) -> FrameAnnotations:
    found = [Annotation.from_row(row) for row in rows]
    return FrameAnnotations(
        annotations=[AnnotationOut.from_domain(a) for a in found if not a.is_prediction],
        predictions=[AnnotationOut.from_domain(a) for a in found if a.is_prediction],
        etag=etag_of_rows(rows),
    )


@router.put(
    "/videos/{video_id}/frames/{frame_number}/annotations",
    response_model=SaveResult,
    summary="Replace a video frame's annotations",
    responses=refusals(PreconditionFailed),
    tags=["annotations"],
)
def save_frame_annotations(
    name: str,
    video_id: int,
    frame_number: int,
    body: AnnotationSave,
    user: CurrentUser,
    repo: TaskProject,
    response: Response,
    if_match: str | None = Header(default=None),
) -> SaveResult:
    saved, tag = saving.save_frame(
        repo,
        video_id,
        frame_number,
        parsing.parse(repo, body.annotations),
        user_id=user.id,
        mark_reviewed=body.mark_reviewed,
        draft=body.draft,
        if_match=if_match,
    )
    response.headers["ETag"] = tag
    return SaveResult(saved=saved, etag=tag)


@router.put(
    "/videos/{video_id}/annotations",
    response_model=VideoSaved,
    summary="Replace the annotations of several frames of a video",
    tags=["annotations"],
)
def save_video_annotations(
    name: str, video_id: int, body: VideoSave, user: CurrentUser, repo: TaskProject
) -> VideoSaved:
    """Each frame as ``PUT .../frames/{frame_number}/annotations`` would, and the ``tracks`` with them, in one
    transaction: a refusal or a failure anywhere leaves every frame and every track as it was. Frames that are
    not named stay. A track that these frames leave without an object is gone. The video's ``frames_at_once``
    says how many one request holds."""
    sent = {number: frame.annotations for number, frame in body.frames.items()}
    return saving_many.save_frames(
        repo,
        video_id,
        parsing.parse_each(repo, sent),
        seen={number: frame.etag for number, frame in body.frames.items() if frame.etag is not None},
        tracks=body.tracks,
        user_id=user.id,
        mark_reviewed=body.mark_reviewed,
        draft=body.draft,
    )
