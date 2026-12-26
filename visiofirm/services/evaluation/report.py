"""A run measured against the final annotations, task by task."""

from __future__ import annotations

from collections.abc import Sequence

from visiofirm.annotypes import AnnotationType, ProjectTask, get_type
from visiofirm.db.evaluations import Compared, EntryT
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import get_run
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.runs import EVALUATION_METHOD, EvaluationRequest, EvaluationResult, TaskEvaluation
from visiofirm.services.evaluation.classification import measure_classes
from visiofirm.services.evaluation.detection import measure_objects, overlaps_in
from visiofirm.services.evaluation.matching import labels_of
from visiofirm.services.evaluation.poses import overlaps_of_poses
from visiofirm.services.evaluation.shapes import same_frame, shared_shape, shared_time
from visiofirm.services.evaluation.text import measure_text


def compute(repo: ProjectRepository, run_id: str, asked: EvaluationRequest) -> EvaluationResult:
    """What the run got right, for the task that is asked about, or each of them."""
    get_run(repo.project_scope, run_id)
    tasks = {task.key: task for task in repo.tasks.all()}
    if asked.task is not None and asked.task not in tasks:
        raise ValidationFailed("Not a task of this project", task=asked.task, tasks=sorted(tasks))
    chosen = [task for key, task in tasks.items() if asked.task in (None, key)]
    return EvaluationResult(
        run_id=run_id,
        method=EVALUATION_METHOD,
        task=asked.task,
        tasks=[_measure(repo, run_id, task, asked) for task in chosen],
    )


def _measure(
    repo: ProjectRepository, run_id: str, task: ProjectTask, asked: EvaluationRequest
) -> TaskEvaluation:
    kind, classes = get_type(task.type_key), repo.for_task(task).classes.names()
    if kind.scope == "timeline":
        videos = repo.evaluations.videos(task.task_id, run_id)
        shared = overlaps_in(videos, same_frame if kind.key == "event" else shared_time, asked)
        metric = _metric(kind, kind.key)
        timed = measure_objects(task, labels_of(classes, videos), shared, asked, metric=metric)
        timed.without_predictions = _without_predictions(videos)
        return timed
    images, left_out = repo.evaluations.images(task.task_id, run_id)
    labels = labels_of(classes, images)
    if kind.scope == "item":
        measured = measure_classes(task, labels, images, asked)
    else:
        poses = kind.key == "keypoints"
        shapes = overlaps_of_poses(images, asked) if poses else overlaps_in(images, shared_shape, asked)
        is_text = task.type_key == "text_region"
        metric = "ocr" if is_text else _metric(kind, "iou")
        measured = measure_objects(task, labels, shapes, asked, metric=metric)
        if is_text:
            measured.ocr = measure_text(shapes, asked.iou_threshold)
    measured.unannotated = left_out
    measured.without_predictions = _without_predictions(images)
    return measured


def _without_predictions(items: Sequence[Compared[EntryT]]) -> int:
    """On how many the run said nothing, whatever confidence is asked for: it may not have gone over them."""
    return sum(not item.predicted for item in items)


def _metric(kind: AnnotationType, otherwise: str) -> str:
    return otherwise if kind.agreement is None else kind.agreement.name
