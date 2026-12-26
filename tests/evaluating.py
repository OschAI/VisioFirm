"""A run with known predictions on known annotations, and what its evaluation says."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path

from conftest import ensure_organisation
from sqlalchemy import Table, insert, select

from visiofirm.annotypes import ProjectTask
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import NewRun, add_run
from visiofirm.db.tables import annotation, run_prediction, timeline_item
from visiofirm.domain import SetupType, VideoRecord
from visiofirm.schemas.runs import EvaluationRequest, TaskEvaluation
from visiofirm.services.evaluation.report import compute

Row = Mapping[str, object]  # an object: what the tables have, and with "confidence" a prediction


def measured(
    tmp_path: Path, images: Sequence[Sequence[Row]], *, kind: str = "box", **asked: float
) -> TaskEvaluation:
    repo, task, run = project_with(tmp_path, images, kind)
    [found] = compute(repo, run, EvaluationRequest(task=task.key, **asked)).tasks
    return found


def project_with(
    tmp_path: Path, images: Sequence[Sequence[Row]], kind: str = "box"
) -> tuple[ProjectRepository, ProjectTask, str]:
    """A project with these objects on its images, their task, and the run that predicted some."""
    video = kind in ("event", "segment")
    name = f"Measured{uuid.uuid4().hex[:8]}"
    setup = SetupType.VIDEO_DETECTION if video else SetupType.BOUNDING_BOX
    repo = ProjectRepository.create(
        tmp_path / name, name=name, setup_type=setup, org_id=ensure_organisation()
    )
    labels = sorted({str(row["label"]) for rows in images for row in rows})
    task = repo.tasks.current()
    if kind != "box":
        task = repo.tasks.add(kind, name=kind, type_key=kind)
    repo.for_task(task).classes.add(labels)
    if video:
        file = str(repo.videos_dir / "a.mp4")
        ids = [repo.videos.add(VideoRecord(0, file, "a.mp4", 4.0, 25.0, 100, 64, 48))]
    else:
        repo.images.add([(str(repo.images.path(f"i{n}.png")), 640, 480) for n in range(len(images))])
        ids = [found.image_id for found in repo.images.all()]
    with transaction() as conn:
        run = add_run(conn, repo.project_scope, NewRun(kind="manual", task_id=task.task_id))

        def put(table: Table, row: Row, **more: object) -> None:
            conn.execute(insert(table).values(task_id=task.task_id, **row, **more))

        for item, rows in zip(ids, images, strict=True):
            for row in rows:
                if video:
                    of = run if "confidence" in row else None
                    put(timeline_item, row, video_id=item, kind=kind, run_id=of)
                elif "confidence" in row:
                    put(run_prediction, row, image_id=item, run_id=run)
                else:
                    put(annotation, row, image_id=item)
    return repo, task, run


def measured_project(tmp_path: Path, images: Sequence[Sequence[Row]]) -> tuple[ProjectRepository, str, str]:
    """A project with a run and a second one that predicted the same."""
    repo, _task, run = project_with(tmp_path, images)
    copied = [column.name for column in run_prediction.columns if column.name not in ("id", "run_id")]
    with transaction() as conn:
        other = add_run(conn, repo.project_scope, NewRun(kind="manual"))
        for row in (
            conn.execute(select(run_prediction).where(run_prediction.c.run_id == run)).mappings().all()
        ):
            conn.execute(insert(run_prediction).values(run_id=other, **{name: row[name] for name in copied}))
    return repo, run, other
