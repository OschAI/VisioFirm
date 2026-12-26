"""A model's events and segments stay of its run, however often the video's answers are saved."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from conftest import ensure_organisation

from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import NewRun, add_run
from visiofirm.db.tables import prediction_run
from visiofirm.domain import SetupType, VideoRecord
from visiofirm.errors import NotFound
from visiofirm.schemas.labels import ItemResponseOut, ItemResponseSave, SchemaUpdate
from visiofirm.services.project_schema.applying import apply_schema
from visiofirm.services.project_schema.reading import read_schema
from visiofirm.services.responses import storing

TASKS = [
    {"key": "drop", "type": "event", "classes": [{"name": "soft"}, {"name": "hard"}]},
    {"key": "hand", "type": "segment", "classes": [{"name": "left"}]},
]
GUESS = {"task": "drop", "label": "soft", "frame": 1, "confidence": 0.5}
HELD = {"task": "hand", "label": "left", "frame": 2, "end_frame": 9, "confidence": 0.7}
MARKED = {"task": "drop", "label": "hard", "frame": 30, "origin": "human"}


def _clip(tmp_path: Path) -> tuple[ProjectRepository, int]:
    name = f"Runs{uuid.uuid4().hex[:8]}"
    repo = ProjectRepository.create(
        tmp_path / name, name=name, setup_type=SetupType.VIDEO_DETECTION, org_id=ensure_organisation()
    )
    document = read_schema(repo)
    tasks = [*document.model_dump()["tasks"], *TASKS]
    changed = type(document).model_validate({**document.model_dump(), "tasks": tasks})
    apply_schema(repo, SchemaUpdate(document=changed, confirm=True))
    video = repo.videos.add(VideoRecord(0, str(repo.videos_dir / "a.mp4"), "a.mp4", 4.0, 25.0, 100, 64, 48))
    assert video is not None
    return repo, video


@pytest.fixture
def clip(tmp_path: Path) -> tuple[ProjectRepository, int]:
    return _clip(tmp_path)


def _save(clip: tuple[ProjectRepository, int], **body: object) -> ItemResponseOut:
    repo, video = clip
    return storing.save_response(repo, video, ItemResponseSave.model_validate(body))


def _as_the_page_sends_it(answer: ItemResponseOut, *, runs: bool = True) -> dict[str, object]:
    fields = {"task", "label", "frame", "end_frame", "values", "confidence", "origin"}
    fields |= {"run_id"} if runs else set()

    def sent(items: list[object]) -> list[dict[str, object]]:
        return [
            {k: v for k, v in item.model_dump().items() if k in fields and v is not None} for item in items
        ]

    return {"values": answer.values, "events": sent(answer.events), "segments": sent(answer.segments)}


def _runs(clip: tuple[ProjectRepository, int]) -> dict[str, int]:
    mine = prediction_run.c.project_id == clip[0].project_id
    with connection() as conn:
        rows = conn.execute(prediction_run.select().where(mine)).mappings()
        return {row["id"]: row["prediction_count"] for row in rows}


@pytest.mark.parametrize("runs", [True, False])
def test_saving_them_again_makes_no_new_run(clip: tuple[ProjectRepository, int], runs: bool) -> None:
    """From the page, which names their run, and from a client that does not."""
    answer = _save(clip, events=[GUESS], segments=[HELD], origin="model:x")
    run = answer.run_id
    assert run is not None
    for _ in range(3):
        body = _as_the_page_sends_it(answer, runs=runs)
        answer = _save(clip, **{**body, "events": [*body["events"], MARKED]})
    assert {item.run_id for item in [*answer.events, *answer.segments] if item.confidence} == {run}
    assert {item.run_id for item in answer.events if item.label == "hard"} == {None}
    assert _runs(clip) == {run: 2} and answer.run_id == run


def test_one_that_was_changed_or_accepted_keeps_the_run_it_names(clip: tuple[ProjectRepository, int]) -> None:
    run = _save(clip, events=[GUESS], origin="model:x").run_id
    moved = {**GUESS, "frame": 8, "run_id": run}
    assert [event.run_id for event in _save(clip, events=[moved]).events] == [run]
    assert _runs(clip) == {run: 1}
    accepted = {key: value for key, value in moved.items() if key != "confidence"}
    assert [event.run_id for event in _save(clip, events=[accepted]).events] == [run]
    assert _runs(clip) == {run: 0}


def test_only_those_that_had_no_run_get_a_new_one(clip: tuple[ProjectRepository, int]) -> None:
    first = _save(clip, events=[GUESS], origin="model:x").run_id
    second = _save(clip, events=[GUESS, {**GUESS, "frame": 5}], origin="model:y")
    assert second.events[0].run_id == first != second.run_id == second.events[1].run_id
    assert _runs(clip) == {first: 1, second.run_id: 1}
    other = {**GUESS, "origin": "model:z"}  # the same moment, found by another model
    third = _save(clip, events=[other], origin="model:z")
    assert third.events[0].run_id not in (first, second.run_id)


def test_a_run_for_the_whole_answer_is_that_of_each(clip: tuple[ProjectRepository, int]) -> None:
    repo, _video = clip
    _save(clip, events=[GUESS], origin="model:x")
    with connection() as conn:
        run = add_run(conn, repo.project_scope, NewRun(kind="manual", model="z"))
        conn.commit()
    assert {event.run_id for event in _save(clip, events=[GUESS, MARKED], run_id=run).events} == {run}


def test_a_run_of_another_project_is_refused(clip: tuple[ProjectRepository, int], tmp_path: Path) -> None:
    theirs = _save(_clip(tmp_path), events=[GUESS], origin="model:x").run_id
    with pytest.raises(NotFound, match="run not found"):
        _save(clip, events=[{**GUESS, "run_id": theirs}])
