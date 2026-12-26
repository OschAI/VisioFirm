"""Whoever waits for a model run is told when it has ended: an event for each kind, which webhooks may ask for."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from fake_models import detect_with, seen
from test_model_runs import _finished, _pre_annotated, _project, estimators
from test_tracking import clip, square

from visiofirm import events
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import SetupType
from visiofirm.errors import ValidationFailed
from visiofirm.inference.tracking.methods import TrackSettings
from visiofirm.services import runs
from visiofirm.services.depth import maps
from visiofirm.services.jobs import JobState
from visiofirm.services.preannotate import text
from visiofirm.services.tracking.running import run_tracking
from visiofirm.services.webhooks import catalogue

__all__ = ["clip", "estimators"]


@pytest.fixture
def told() -> Iterator[list[events.Event]]:
    """The events that a webhook could be sent."""
    found: list[events.Event] = []

    def keep(event: events.Event) -> None:
        if event.action.endswith(".completed") and catalogue.event_matches(event.action, ["*"]):
            found.append(event)

    events.subscribe("*", keep)
    yield found
    events.unsubscribe(keep)


def _break_one(repo: ProjectRepository) -> None:
    (repo.images_dir / "1.png").write_bytes(b"not a picture")


def test_a_detection_run_tells_that_it_ended(tmp_path, monkeypatch, told) -> None:
    detect_with(monkeypatch, seen("car", 0.9))
    repo = _project(tmp_path)
    _break_one(repo)
    _pre_annotated(repo, mode="custom-model", model="/srv/models/mine.pt")
    (event,), (run,) = told, runs.list_runs(repo)
    assert (event.action, event.project_id) == ("preannotation.completed", repo.project_id)
    assert event.details == {
        "run_id": run.id,
        "model": "mine.pt",
        "processed": 2,
        "skipped": 1,
        "predictions": 2,
    }


def test_an_ocr_run_tells_what_it_told(tmp_path, monkeypatch, told) -> None:
    engine = SimpleNamespace(name="fake")
    monkeypatch.setattr(text, "borrow_engine", lambda name: nullcontext(engine))
    monkeypatch.setattr(text, "read_text", lambda *_args, **_how: [])
    repo = _project(tmp_path, SetupType.OCR)
    _break_one(repo)
    _pre_annotated(repo, mode="ocr")
    (event,), (run,) = told, runs.list_runs(repo)
    assert event.action == "ocr.completed"
    assert event.details == {
        "run_id": run.id,
        "engine": "fake",
        "processed": 2,
        "skipped": 1,
        "predictions": 0,
    }


def test_a_depth_run_tells_that_it_ended(tmp_path, monkeypatch, told, estimators) -> None:
    repo = _project(tmp_path)
    answers = iter([None, ValidationFailed("not a picture"), None])

    def estimate(*_args: object, **_how: object) -> None:
        if (failure := next(answers)) is not None:
            raise failure

    monkeypatch.setattr(maps, "estimate_for_image", estimate)
    _finished(lambda jobs: maps.estimate_project(jobs, repo, model="moge-2-vits", device="cpu", refresh=True))
    (event,) = told
    assert (event.action, event.project_id) == ("depth.completed", repo.project_id)
    assert event.details == {"model": "moge-2-vits", "processed": 2, "skipped": 1}


def test_a_tracking_run_tells_that_it_ended(clip, told) -> None:
    repo, video = clip
    run_tracking(repo, video, {4: [square(4)], 9: [square(9)]}, 30, TrackSettings("interpolate"))
    (event,), run = told, runs.list_runs(repo)[0]
    assert (event.action, event.project_id) == ("tracking.completed", repo.project_id)
    assert event.target == str(video.video_id)
    assert event.details == {
        "run_id": run.id,
        "video": "square.mp4",
        "model": "interpolate",
        "frames": 4,
        "predictions": 4,
    }


@pytest.mark.parametrize("pictures", [0, 2])
def test_a_run_that_did_nothing_tells_nothing(
    tmp_path: Path, monkeypatch, told, estimators, pictures
) -> None:
    detect_with(monkeypatch, seen("car", 0.9))
    repo = _project(tmp_path, pictures=pictures)
    for picture in repo.images_dir.iterdir():
        picture.write_bytes(b"not a picture")
    wanted = JobState.FAILED if pictures else JobState.COMPLETED
    assert _pre_annotated(repo).state is wanted
    depth = _finished(
        lambda jobs: maps.estimate_project(jobs, repo, model="moge-2-vits", device="cpu", refresh=True)
    )
    assert depth.state is wanted and told == []
