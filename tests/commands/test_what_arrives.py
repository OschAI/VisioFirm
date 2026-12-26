"""What a command was given reaches the server as it was meant, and its answer is told as it is."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from tests.commands.conftest import Run, pictures
from tests.numbered_clips import FRAMES, steady
from visiofirm import Client, Project

BOX = {"label": "cat", "bbox": [5, 5, 10, 10]}


@pytest.fixture
def filmed(sdk: Client, tmp_path: Path) -> Project:
    """A project of two videos."""
    clips = [str(steady(tmp_path / name)) for name in ("one.mp4", "two.mp4")]
    name = f"Filmed{time.time_ns()}"
    return sdk.create_project(name, setup_type="Video Detection", classes=["cat"], files=clips)


def _suggest(sdk: Client, project: Project, video_id: int, frame: int) -> None:
    suggestion = {**BOX, "confidence": 0.9, "origin": "tracker:csrt"}
    sdk.request(
        "PUT",
        f"/projects/{project.name}/videos/{video_id}/frames/{frame}/annotations",
        json={"annotations": [suggestion], "draft": True},
    )


def test_accept_takes_those_of_its_video_alone(run: Run, sdk: Client, filmed: Project) -> None:
    one, two = [video.id for video in filmed.videos()]
    for video_id in (one, two):
        _suggest(sdk, filmed, video_id, 1)
    ended = run("accept", "--project", filmed.name, "--video", str(two))
    assert ended.code == 0 and "Accepted 1 suggestion(s)" in ended.out
    assert len(filmed.video_annotations(one)[1].predictions) == 1
    assert len(filmed.video_annotations(two)[1].annotations) == 1


def test_track_goes_to_the_last_frame_and_no_further(
    run: Run, filmed: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = filmed.videos()[0]
    for frame in (0, FRAMES - 1):
        filmed.save_frame_annotations(video.id, frame, [BOX])
    asked, track = [], Project.track

    def noted(project: Project, video_id: int, *, end_frame: int, **how: object) -> object:
        asked.append(end_frame)
        return track(project, video_id, end_frame=end_frame, **how)

    monkeypatch.setattr(Project, "track", noted)
    ended = run("track", str(video.id), "--project", filmed.name, "--method", "interpolate")
    assert ended.code == 0 and asked == [FRAMES - 1]
    assert filmed.video_annotations(video.id)[FRAMES - 2].predictions


def test_status_tells_of_new_commits_when_there_are_some(
    run: Run, sdk: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = f"Behind{time.time_ns()}"
    photos = [pictures(tmp_path / "photos")]
    project = sdk.create_project(name, setup_type="Bounding Box", classes=["cat"], files=photos)
    project.save_annotations("p0.png", [BOX])
    project.commit("first")
    assert run("clone", name, "mine").code == 0
    monkeypatch.chdir(tmp_path / "mine")
    assert "new commits" not in run("status").out
    project.save_annotations("p1.png", [BOX])
    project.commit("second")
    assert "new commits on the server" in run("status").out
    assert run("pull").code == 0 and "new commits" not in run("status").out
