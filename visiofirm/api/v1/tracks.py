"""Persistent video tracks and their per-track and per-frame attributes."""

from __future__ import annotations

from fastapi import APIRouter, status

from visiofirm.api.deps import CurrentUser, Projects, ReadableProject, TaskProject
from visiofirm.schemas import TrackAttributeOut, TrackAttributeSet, TrackCreate, TrackOut, TrackUpdate
from visiofirm.services import video_tracks

router = APIRouter(prefix="/projects/{name}", tags=["tracks"])


@router.get(
    "/videos/{video_id}/tracks",
    response_model=list[TrackOut],
    summary="List a video's persistent tracks",
)
def list_tracks(name: str, video_id: int, user: CurrentUser, repo: ReadableProject) -> list[TrackOut]:
    return video_tracks.list_tracks(repo, video_id)


@router.post(
    "/videos/{video_id}/tracks",
    response_model=TrackOut,
    status_code=status.HTTP_201_CREATED,
    summary="Start a track on a video",
)
async def create_track(
    name: str, video_id: int, body: TrackCreate, user: CurrentUser, repo: Projects
) -> TrackOut:
    return video_tracks.create_track(repo, video_id, body, user_id=user.id)


@router.patch("/tracks/{track_id}", response_model=TrackOut, summary="Change a track's label or attributes")
async def update_track(
    name: str, track_id: int, body: TrackUpdate, user: CurrentUser, repo: TaskProject
) -> TrackOut:
    return video_tracks.update_track(repo, track_id, body)


@router.patch(
    "/tracks/{track_id}/attributes",
    response_model=TrackAttributeOut,
    summary="Set an attribute on a track, for one frame, until the next change or to the end",
)
async def set_track_attribute(
    name: str, track_id: int, body: TrackAttributeSet, user: CurrentUser, repo: TaskProject
) -> TrackAttributeOut:
    return video_tracks.set_track_attribute(repo, track_id, body)
