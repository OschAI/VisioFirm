"""Whole tracks through the Python SDK, blocking and async, against a real server."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from live_server import serving

import visiofirm
from visiofirm import AsyncClient, Client
from visiofirm.accounts.access import project_root
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import VideoRecord
from visiofirm.errors import Conflict, FramesChanged, Stale
from visiofirm.sdk import Project


@pytest.fixture(scope="module")
def server() -> Iterator[dict[str, str]]:
    init_db()
    create_user("Whole", "Track", "wholetrack", "whole@test.local", "whole-secret", "acme")
    key = generate_api_key(get_user_by_username("wholetrack").id)
    with serving(visiofirm.create_app()) as url:
        yield {"url": url, "key": key}


@pytest.fixture(scope="module")
def project(server) -> Project:
    made = Client(server["url"], api_key=server["key"]).create_project(
        "WholeMoves", setup_type="Video Detection", classes=["square"]
    )
    ProjectRepository.open(project_root("WholeMoves")).videos.add(
        VideoRecord(0, "clip.mp4", "clip.mp4", 2.0, 5.0, 10, 160, 120)
    )
    return made


@pytest.fixture(scope="module")
def video_id(project) -> int:
    return project.videos()[0].id


def _box(n: int) -> dict[str, object]:
    return {"label": "square", "bbox": [10 + 5 * n, 40, 30, 30]}


def _frames_by_track(project, video_id: int) -> dict[int, list[int]]:
    found: dict[int, list[int]] = {}
    for number, frame in project.video_annotations(video_id).items():
        for annotation in frame.annotations:
            found.setdefault(annotation.track_id, []).append(number)
    return found


@pytest.fixture
def tracked(project, video_id) -> int:
    """The square on frames 0 to 5, as one track."""
    track = project.create_track(video_id, "square").id
    sent = {n: [{**_box(n), "track_id": track}] for n in range(6)}
    stored = project.save_video_annotations(video_id, sent)
    read = project.video_annotations(video_id)
    assert stored.etags == {n: read[n].etag for n in range(6)}
    return track


def test_sdk_changes_whole_tracks(project, video_id, tracked):
    etags = {n: frame.etag for n, frame in project.video_annotations(video_id).items()}
    rest = project.split_track(tracked, 3, etags=etags).track
    assert rest is not None
    assert _frames_by_track(project, video_id) == {tracked: [0, 1, 2], rest.id: [3, 4, 5]}
    with pytest.raises(FramesChanged) as refused:
        project.delete_track(rest.id, etags=etags)
    assert refused.value.context["frames"] == [3, 4, 5] and not isinstance(refused.value, Stale)
    both = [{**_box(2), "track_id": tracked}, {**_box(2), "track_id": rest.id}]
    project.save_frame_annotations(video_id, 2, both)
    with pytest.raises(Conflict) as shared:
        project.merge_tracks(rest.id, tracked)
    assert shared.value.context["frames"] == [2]
    project.save_frame_annotations(video_id, 2, both[:1])
    (whole,) = [t for t in project.tracks(video_id) if t.id == rest.id]
    assert set(whole.merge(tracked).etags) == {3, 4, 5}
    assert _frames_by_track(project, video_id) == {tracked: [0, 1, 2, 3, 4, 5]}
    assert project.delete_track(tracked).track is None
    assert tracked not in {t.id for t in project.tracks(video_id)}


def test_the_async_sdk_changes_whole_tracks(server, project, video_id, tracked):
    async def run() -> int:
        async with AsyncClient(server["url"], api_key=server["key"]) as client:
            there = await client.project("WholeMoves")
            rest = (await there.split_track(tracked, 3)).track
            assert rest is not None
            await there.merge_tracks(tracked, rest.id)
            return rest.id

    left = asyncio.run(run())
    assert _frames_by_track(project, video_id) == {left: [0, 1, 2, 3, 4, 5]}
