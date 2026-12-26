"""Persistent video tracks and their per-track and per-frame attributes."""

from __future__ import annotations

from fastapi import APIRouter, status

from visiofirm.api.deps import CurrentUser, Projects, ReadableProject, TaskProject
from visiofirm.schemas.tracks import (
    TrackAttributeOut,
    TrackAttributeSet,
    TrackChanged,
    TrackCreate,
    TrackMerge,
    TrackOut,
    TrackSplit,
    TrackUpdate,
    WholeTrackChange,
)
from visiofirm.services import video_tracks, whole_tracks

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
def create_track(name: str, video_id: int, body: TrackCreate, user: CurrentUser, repo: Projects) -> TrackOut:
    return video_tracks.create_track(repo, video_id, body, user_id=user.id)


@router.patch("/tracks/{track_id}", response_model=TrackOut, summary="Change a track's label or attributes")
def update_track(
    name: str, track_id: int, body: TrackUpdate, user: CurrentUser, repo: TaskProject
) -> TrackOut:
    """Another class is of all its objects, on every frame at once."""
    return video_tracks.update_track(repo, track_id, body)


@router.post("/tracks/{track_id}/split", response_model=TrackChanged, summary="Split a track at a frame")
def split_track(
    name: str, track_id: int, body: TrackSplit, user: CurrentUser, repo: Projects
) -> TrackChanged:
    """What the track has from ``at_frame`` on goes to a new track of the same class and values, all of it or
    nothing."""
    return whole_tracks.split_track(repo, track_id, body.at_frame, seen=body.etags, user_id=user.id)


@router.post(
    "/tracks/{track_id}/merge", response_model=TrackChanged, summary="Merge a track into another one"
)
def merge_tracks(
    name: str, track_id: int, body: TrackMerge, user: CurrentUser, repo: Projects
) -> TrackChanged:
    """All its objects go to the track ``into``, and it is gone. That one keeps its values, and gets those that
    only the first has. Two tracks that share a frame are not merged: 409, with the ``frames``, and nothing
    is changed. ``etags`` has the frames of both."""
    return whole_tracks.merge_tracks(repo, track_id, body.into, seen=body.etags)


@router.post("/tracks/{track_id}/delete", response_model=TrackChanged, summary="Delete a track")
def delete_track(
    name: str, track_id: int, body: WholeTrackChange, user: CurrentUser, repo: Projects
) -> TrackChanged:
    """All its objects go with it, on every frame at once; suggestions among them are rejected."""
    return whole_tracks.delete_track(repo, track_id, seen=body.etags)


@router.patch(
    "/tracks/{track_id}/attributes",
    response_model=TrackAttributeOut,
    summary="Set an attribute on a track, for one frame, until the next change or to the end",
)
def set_track_attribute(
    name: str, track_id: int, body: TrackAttributeSet, user: CurrentUser, repo: TaskProject
) -> TrackAttributeOut:
    return video_tracks.set_track_attribute(repo, track_id, body)
