"""What a prediction run says it found, by class, follows the classes when they are renamed or merged."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from conftest import ensure_organisation

from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import get_run
from visiofirm.domain import Annotation, AnnotationKind, BBox, SetupType
from visiofirm.schemas.classes import TaskCreate
from visiofirm.services import annotation_tasks, runs


@pytest.fixture
def repo(tmp_path: Path) -> ProjectRepository:
    folder = tmp_path / f"Counts{uuid.uuid4().hex[:8]}"
    made = ProjectRepository.create(
        folder, name=folder.name, setup_type=SetupType.MULTI_TASK, org_id=ensure_organisation()
    )
    for key in ("one", "two"):
        annotation_tasks.add_task(made, TaskCreate(key=key, type="box", classes=["car", "bus"]))
    made.images.add([(str(made.images.path("a.png")), 64, 48)])
    return made


def _found(repo: ProjectRepository, task: str, *labels: str) -> list[Annotation]:
    task_id = repo.tasks.named(task).task_id
    return [
        Annotation(label, AnnotationKind.RECT, box=BBox(n, 1, 5, 5), confidence=0.5, task_id=task_id)
        for n, label in enumerate(labels, 1)
    ]


def _counts(repo: ProjectRepository, run_id: str) -> dict[str, int]:
    return get_run(repo.project_scope, run_id).by_class


def _put(repo: ProjectRepository, run_id: str, found: list[Annotation]) -> None:
    image_id = repo.images.all()[0].image_id
    repo.predictions.put({image_id: found}, run_id=run_id, replace=True)


def test_a_renamed_class_is_renamed_in_the_counts_of_its_runs(repo: ProjectRepository) -> None:
    run = runs.create_run(repo, kind="detect", model="m").id
    _put(repo, run, _found(repo, "one", "car", "car"))
    one = repo.for_task("one")
    one.classes.rename("car", "van")
    assert _counts(repo, run) == {"van": 2}
    _put(repo, run, _found(repo, "one", "van"))
    assert _counts(repo, run) == {"van": 1}
    one.classes.merge(["van"], "bus")
    assert _counts(repo, run) == {"bus": 1}


def test_a_run_from_before_its_predictions_were_kept_follows_too(repo: ProjectRepository) -> None:
    """An upgraded project has runs with counts alone."""
    run = runs.create_run(repo, kind="detect", model="m", prediction_count=3, by_class={"car": 3}).id
    repo.for_task("two").classes.rename("car", "van")
    assert _counts(repo, run) == {"car": 3}  # the run is the first task's
    repo.for_task("one").classes.rename("car", "van")
    assert _counts(repo, run) == {"van": 3}


def test_a_run_of_two_tasks_keeps_what_it_found_for_the_other(repo: ProjectRepository) -> None:
    run = runs.create_run(repo, kind="detect", model="m").id
    _put(repo, run, [*_found(repo, "one", "car", "car"), *_found(repo, "two", "car")])
    repo.for_task("two").classes.rename("car", "van")
    assert _counts(repo, run) == {"car": 2, "van": 1}
    repo.for_task("one").classes.rename("car", "van")
    assert _counts(repo, run) == {"van": 3}
