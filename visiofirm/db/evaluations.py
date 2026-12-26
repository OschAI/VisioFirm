"""What a run predicted beside what people made final, and the evaluations that were made of it."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Generic, Protocol, TypeVar

from pydantic import JsonValue
from sqlalchemy import Connection, func, insert, or_, select
from sqlalchemy.engine import RowMapping

from visiofirm.db.engine import connection, transaction
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import (
    _now,
    annotation,
    evaluation,
    image,
    project_task,
    run_prediction,
    timeline_item,
    users,
    video,
)
from visiofirm.db.tasks import Tasks
from visiofirm.domain import Annotation
from visiofirm.errors import NotFound
from visiofirm.schemas.runs import EVALUATION_METHOD, EvaluationOut, EvaluationResult


class Entry(Protocol):
    """An annotation, an event or a segment; a prediction has a confidence."""

    @property
    def label(self) -> str: ...

    @property
    def confidence(self) -> float | None: ...


EntryT = TypeVar("EntryT", bound=Entry)


@dataclass(frozen=True, slots=True)
class Compared(Generic[EntryT]):
    """An image or a video: what is final on it, and what a run predicted there."""

    item_id: int
    filename: str
    final: Sequence[EntryT]
    predicted: Sequence[EntryT]


@dataclass(frozen=True, slots=True)
class Timed:
    """An event, or a segment up to ``end_frame``."""

    label: str
    confidence: float | None
    frame: int
    end_frame: int | None = None


@dataclass(slots=True)
class _Found(Generic[EntryT]):
    """An item as its rows are read."""

    path: str
    final: list[EntryT] = field(default_factory=list)
    predicted: list[EntryT] = field(default_factory=list)

    def compared(self, item_id: int) -> Compared[EntryT]:
        return Compared(item_id, Path(self.path).name, self.final, self.predicted)


@dataclass(frozen=True, slots=True)
class NewEvaluation:
    run_id: str
    baseline_run_id: str | None
    task: str | None  # its key
    parameters: Mapping[str, JsonValue]
    result: EvaluationResult
    baseline: EvaluationResult | None
    created_by: int | None


class Evaluations:
    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    # --------------------------------------------------------- to be measured
    def images(self, task_id: int, run_id: str) -> tuple[list[Compared[Annotation]], int]:
        """The images with something to measure, and on how many the run predicted that are left out.

        The task is one of this project, and so are its images: naming the project too lets PostgreSQL go over all of
        its images for each annotation while it has not counted them.

        An image that a person has neither annotated nor approved has no final annotations to measure against.
        """
        shown = (image.c.path, image.c.reviewed_at)
        final = (
            select(annotation, *shown)
            .join(image, image.c.id == annotation.c.image_id)
            .where(annotation.c.task_id == task_id, annotation.c.confidence.is_(None))
            .order_by(annotation.c.id)
        )
        written = (
            select(run_prediction, *shown)
            .join(image, image.c.id == run_prediction.c.image_id)
            .where(run_prediction.c.task_id == task_id, run_prediction.c.run_id == run_id)
            .order_by(run_prediction.c.id)
        )
        found: dict[int, _Found[Annotation]] = {}
        measured: set[int] = set()
        with connection() as conn:
            for row in conn.execute(final):
                of_image = found.setdefault(row.image_id, _Found(row.path))
                of_image.final.append(Annotation.from_row(row._asdict()))
                measured.add(row.image_id)
            for row in conn.execute(written):
                of_image = found.setdefault(row.image_id, _Found(row.path))
                of_image.predicted.append(Annotation.from_row(row._asdict()))
                if row.reviewed_at is not None:
                    measured.add(row.image_id)
        return [found[item_id].compared(item_id) for item_id in sorted(measured)], len(found) - len(measured)

    def videos(self, task_id: int, run_id: str) -> list[Compared[Timed]]:
        """The videos with final events or segments, or some of the run."""
        chosen = or_(timeline_item.c.confidence.is_(None), timeline_item.c.run_id == run_id)
        items = (
            select(timeline_item, video.c.path)
            .join(video, video.c.id == timeline_item.c.video_id)
            .where(video.c.project_id == self._scope.project_id, timeline_item.c.task_id == task_id, chosen)
            .order_by(timeline_item.c.id)
        )
        found: dict[int, _Found[Timed]] = {}
        with connection() as conn:
            for row in conn.execute(items).mappings():
                of_video = found.setdefault(row["video_id"], _Found(row["path"]))
                side = of_video.final if row["confidence"] is None else of_video.predicted
                side.append(Timed(row["label"], row["confidence"], row["frame"], row["end_frame"]))
        return [found[item_id].compared(item_id) for item_id in sorted(found)]

    # ----------------------------------------------------------------- stored
    def add(self, made: NewEvaluation) -> EvaluationOut:
        new = insert(evaluation).values(
            project_id=self._scope.project_id,
            run_id=made.run_id,
            baseline_run_id=made.baseline_run_id,
            parameters=json.dumps(dict(made.parameters), sort_keys=True),
            result=made.result.model_dump_json(),
            baseline_result=made.baseline.model_dump_json() if made.baseline is not None else None,
            created_by=made.created_by,
            created_at=_now(),
        )
        with transaction() as conn:
            tasks = {task.key: task.task_id for task in Tasks(self._scope).hold(conn)}
            if made.task is not None and made.task not in tasks:
                raise NotFound("Task not found", task=made.task)
            of_task = new.values(task_id=tasks[made.task] if made.task is not None else None)
            made_id = conn.execute(of_task.returning(evaluation.c.id)).scalar_one()
            row = conn.execute(_EVALUATIONS.where(evaluation.c.id == made_id)).mappings().one()
        return self._out(row)

    def get(self, evaluation_id: int) -> EvaluationOut:
        chosen = (evaluation.c.id == evaluation_id, evaluation.c.project_id == self._scope.project_id)
        with connection() as conn:
            row = conn.execute(_EVALUATIONS.where(*chosen)).mappings().first()
            if row is None:
                raise NotFound("Evaluation not found", evaluation_id=evaluation_id)
            return self._with_age(conn, [self._out(row)])[0]

    def all(self, *, run_id: str | None, limit: int) -> list[EvaluationOut]:
        """The newest first; ``run_id`` for those of one run."""
        chosen = [evaluation.c.project_id == self._scope.project_id]
        if run_id is not None:
            chosen.append(evaluation.c.run_id == run_id)
        newest_first = (evaluation.c.created_at.desc(), evaluation.c.id.desc())
        with connection() as conn:
            rows = conn.execute(_EVALUATIONS.where(*chosen).order_by(*newest_first).limit(limit)).mappings()
            return self._with_age(conn, [self._out(row) for row in rows])

    def _with_age(self, conn: Connection, found: list[EvaluationOut]) -> list[EvaluationOut]:
        """Mark those that were measured in an earlier way, and which of them can be measured again."""
        stored = _Stored(conn, self._scope)
        for made in found:
            if made.result.method != EVALUATION_METHOD:
                made.outdated = True
                made.repeatable = stored.has_all(made.run_id, made.result) and (
                    made.baseline is None or stored.has_all(made.baseline_run_id, made.baseline)
                )
        return found

    def _out(self, row: RowMapping) -> EvaluationOut:
        first, last, baseline = row["first_name"], row["last_name"], row["baseline_result"]
        return EvaluationOut(
            id=row["id"],
            project=self._scope.root.name,
            run_id=row["run_id"],
            baseline_run_id=row["baseline_run_id"],
            task=row["task_key"],
            parameters=json.loads(row["parameters"] or "{}"),
            created_by=row["created_by"],
            created_by_name=f"{first} {last}".strip() if first or last else None,
            created_at=row["created_at"],
            result=EvaluationResult.model_validate_json(row["result"]),
            baseline=EvaluationResult.model_validate_json(baseline) if baseline else None,
        )


class _Stored:
    """The predictions that runs still have, asked for once for each run and confidence."""

    def __init__(self, conn: Connection, scope: ProjectScope) -> None:
        self._conn = conn
        self._scope = scope
        self._counted: dict[tuple[str, float], Counter[tuple[str, int]]] = {}

    def has_all(self, run_id: str | None, measured: EvaluationResult) -> bool:
        """Whether each image and video still has as many of the run's predictions as were measured on it."""
        return run_id is not None and all(
            item.item_id is not None
            and self._of(run_id, task.confidence_threshold)[task.task, item.item_id] >= item.predictions
            for task in measured.tasks
            for item in task.items
            if item.predictions
        )

    def _of(self, run_id: str, least: float) -> Counter[tuple[str, int]]:
        """How many of at least this confidence there are, by the task's key and the image or video."""
        if (run_id, least) not in self._counted:
            self._counted[run_id, least] = self._count(run_id, least)
        return self._counted[run_id, least]

    def _count(self, run_id: str, least: float) -> Counter[tuple[str, int]]:
        found: Counter[tuple[str, int]] = Counter()
        for table, item in (
            (run_prediction, run_prediction.c.image_id),
            (timeline_item, timeline_item.c.video_id),
        ):
            counted = (
                select(project_task.c.key, item, func.count())
                .join(project_task, project_task.c.id == table.c.task_id)
                .where(
                    self._scope.of_active_tasks(table), table.c.run_id == run_id, table.c.confidence >= least
                )
                .group_by(project_task.c.key, item)
            )
            for key, item_id, predictions in self._conn.execute(counted):
                found[key, item_id] = predictions
        return found


_EVALUATIONS = (
    select(evaluation, users.c.first_name, users.c.last_name, project_task.c.key.label("task_key"))
    .outerjoin(users, users.c.id == evaluation.c.created_by)
    .outerjoin(project_task, project_task.c.id == evaluation.c.task_id)
)
