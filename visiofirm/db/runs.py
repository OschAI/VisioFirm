"""Prediction runs: one row per write of model, agent or import predictions, with the counts it produced."""

from __future__ import annotations

import json
import uuid
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import JsonValue
from sqlalchemy import Connection, delete, func, insert, or_, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.sql import ColumnElement

from visiofirm.db.annotation_scope import Conditions
from visiofirm.db.engine import among, connection
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import (
    _now,
    annotation,
    prediction_run,
    project_task,
    run_prediction,
    users,
)
from visiofirm.db.tasks import Tasks
from visiofirm.errors import NotFound
from visiofirm.schemas.runs import PredictionRunOut, RunKind


@dataclass(frozen=True, slots=True)
class NewRun:
    """A run to record: what wrote the predictions, for whom, and how many so far."""

    kind: RunKind
    model: str = ""
    version: str | None = None
    parameters: Mapping[str, JsonValue] = field(default_factory=dict)
    origin: str | None = None
    task_id: int | None = None
    user_id: int | None = None
    image_count: int = 0
    prediction_count: int = 0
    by_class: Mapping[str, int] = field(default_factory=dict)


def add_run(conn: Connection, scope: ProjectScope, run: NewRun) -> str:
    """Store a run; its new id. Refused if its task was deleted meanwhile."""
    if run.task_id is not None and run.task_id not in {task.task_id for task in Tasks(scope).hold(conn)}:
        raise NotFound("Task not found", task_id=run.task_id)
    run_id = uuid.uuid4().hex
    conn.execute(
        insert(prediction_run).values(
            id=run_id,
            project_id=scope.project_id,
            task_id=run.task_id,
            kind=run.kind,
            model=run.model,
            version=run.version,
            parameters=json.dumps(dict(run.parameters), sort_keys=True, separators=(",", ":")),
            origin=run.origin,
            created_by=run.user_id,
            created_at=_now(),
            image_count=run.image_count,
            prediction_count=run.prediction_count,
            by_class=_dump_counts(run.by_class),
        )
    )
    return run_id


def add_to_counts(
    conn: Connection, scope: ProjectScope, run_id: str, *, labels: Mapping[str, int], images: int = 0
) -> None:
    """Add one write's labels and images to a run's counts, or take them off where they are negative.

    The run is locked as it is read: two writes at once are both counted.
    """
    if not any(labels.values()) and not images:
        return
    row = conn.execute(
        select(prediction_run.c.by_class, prediction_run.c.image_count, prediction_run.c.prediction_count)
        .where(prediction_run.c.id == run_id, prediction_run.c.project_id == scope.project_id)
        .with_for_update(key_share=True)
    ).first()
    if row is None:
        return
    counts = _load_counts(row.by_class)
    for label, change in labels.items():
        counts[label] = counts.get(label, 0) + change
    conn.execute(
        update(prediction_run)
        .where(prediction_run.c.id == run_id)
        .values(
            image_count=max(0, row.image_count + images),
            prediction_count=max(0, row.prediction_count + sum(labels.values())),
            by_class=_dump_counts({label: count for label, count in counts.items() if count > 0}),
        )
    )


def rename_in_counts(
    conn: Connection, scope: ProjectScope, task_id: int, names: Collection[str], label: str
) -> None:
    """Count what runs found for a task's classes ``names`` under ``label``, once their predictions have it.

    A run is of one task, and has counts alone where it is older than the copies of its predictions. Of another
    task, or with predictions of one, it keeps what is still called so there.
    """
    changed = select(run_prediction.c.run_id).where(
        run_prediction.c.task_id == task_id, run_prediction.c.label == label
    )
    of_task = or_(prediction_run.c.task_id == task_id, prediction_run.c.id.in_(changed))
    ours = (prediction_run.c.project_id == scope.project_id, prediction_run.c.by_class.is_not(None), of_task)
    found = conn.execute(select(prediction_run.c.id, prediction_run.c.by_class).where(*ours)).all()
    counted = {run_id: _load_counts(by_class) for run_id, by_class in found}
    named = sorted(run_id for run_id, counts in counted.items() if not counts.keys().isdisjoint(names))
    if not named:
        return
    column = (run_prediction.c.run_id, run_prediction.c.label)
    left = (
        select(*column, func.count()).where(among(column[0], named), column[1].in_(names)).group_by(*column)
    )
    stays = {(run_id, name): number for run_id, name, number in conn.execute(left)}
    for run_id in named:
        gone = {
            name: max(0, counted[run_id].get(name, 0) - stays.get((run_id, name), 0)) for name in set(names)
        }
        labels = {name: -number for name, number in gone.items()} | {label: sum(gone.values())}
        add_to_counts(conn, scope, run_id, labels=labels)


class RunCounts:
    """What one write adds to its runs' counts or takes off them, stored once, at its end.

    By then it has everything else it changes: runs are the last that a write locks, in the order of their ids.
    """

    def __init__(self) -> None:
        self._labels: defaultdict[str, Counter[str]] = defaultdict(Counter)
        self._images: Counter[str] = Counter()

    def count(self, run_id: str, label: str, predictions: int) -> None:
        self._labels[run_id][label] += predictions

    def count_image(self, run_id: str, images: int) -> None:
        self._images[run_id] += images

    def store(self, conn: Connection, scope: ProjectScope) -> None:
        for run_id in sorted({*self._labels, *self._images}):
            add_to_counts(conn, scope, run_id, labels=self._labels[run_id], images=self._images[run_id])


# ------------------------------------------------- what its runs wrote on an image
_Pair = tuple[int, str]  # an image and a run


def written_pairs(conn: Connection, image_ids: Collection[int], run_ids: Collection[str]) -> set[_Pair]:
    """Which of these runs have predictions on record on which of these images."""
    if not run_ids:
        return set()
    on = (run_prediction.c.image_id, run_prediction.c.run_id)
    chosen = (among(on[0], image_ids), among(on[1], run_ids))
    return {(image_id, run_id) for image_id, run_id in conn.execute(select(*on).where(*chosen).distinct())}


def forget_predictions(conn: Connection, pending: Conditions, mine: ColumnElement[bool]) -> RunCounts:
    """Take what the runs of these pending proposals wrote on their images off the record, and off the counts."""
    counts = RunCounts()
    named = select(annotation.c.run_id, annotation.c.image_id).where(annotation.c.run_id.is_not(None))
    images_of: dict[str, set[int]] = defaultdict(set)
    for run_id, image_id in conn.execute(named.where(*pending).distinct()):
        images_of[run_id].add(image_id)
    for run_id, images in images_of.items():
        there = (run_prediction.c.run_id == run_id, among(run_prediction.c.image_id, images))
        gone = delete(run_prediction).where(mine, *there).returning(run_prediction.c.label)
        for label, predictions in Counter(conn.execute(gone).scalars()).items():
            counts.count(run_id, label, -predictions)
        left = written_pairs(conn, images, [run_id])  # another task's may be
        counts.count_image(run_id, len(left) - len(images))
    return counts


def record_writes(conn: Connection, rows: Sequence[Mapping[str, object]], counts: RunCounts) -> None:
    """Keep a copy of the predictions runs just wrote, and count them: classes, predictions and images."""
    written: dict[_Pair, Counter[str]] = defaultdict(Counter)
    kept = []
    for row in rows:
        image_id, run_id = row["image_id"], row["run_id"]
        if isinstance(image_id, int) and isinstance(run_id, str):
            written[image_id, run_id][str(row["label"])] += 1
            kept.append(row)
    had = written_pairs(conn, {image_id for image_id, _ in written}, {run_id for _, run_id in written})
    keep_predictions(conn, kept)
    for pair, labels in written.items():
        for label, count in labels.items():
            counts.count(pair[1], label, count)
        if pair not in had:
            counts.count_image(pair[1], 1)


def keep_predictions(conn: Connection, rows: Iterable[Mapping[str, object]]) -> None:
    """Copy predictions as their run wrote them, out of reach of what people do with them."""
    columns = [c.name for c in run_prediction.columns if c.name != "id"]
    kept = [{name: row[name] for name in columns} for row in rows]
    if kept:
        conn.execute(insert(run_prediction), kept)


def restore_predictions(
    conn: Connection, scope: ProjectScope, image_id: int, rows: Sequence[Mapping[str, object]]
) -> None:
    """Forget the runs whose proposals an undo takes back, and put back those it brings back."""
    proposed = (
        annotation.c.image_id == image_id,
        annotation.c.confidence.is_not(None),
        annotation.c.run_id.is_not(None),
    )
    pending = set(conn.execute(select(annotation.c.run_id).where(*proposed).distinct()).scalars())
    back = [row for row in rows if row.get("run_id") and row.get("confidence") is not None]
    here = run_prediction.c.image_id == image_id
    undone = pending - {row["run_id"] for row in back}
    if undone:
        conn.execute(delete(run_prediction).where(here, run_prediction.c.run_id.in_(undone)))
    if back:
        on_record = set(conn.execute(select(run_prediction.c.run_id).where(here).distinct()).scalars())
        ours = prediction_run.c.project_id == scope.project_id
        known = set(conn.execute(select(prediction_run.c.id).where(ours)).scalars())
        missing = [row for row in back if row["run_id"] in known - on_record]
        keep_predictions(conn, ({**row, "image_id": image_id} for row in missing))


# ---------------------------------------------------------------------- read
_RUNS = (
    select(prediction_run, project_task.c.key.label("task_key"), users.c.first_name, users.c.last_name)
    .outerjoin(project_task, project_task.c.id == prediction_run.c.task_id)
    .outerjoin(users, users.c.id == prediction_run.c.created_by)
)


def get_run(scope: ProjectScope, run_id: str) -> PredictionRunOut:
    """The run, if it is this project's; NotFound otherwise."""
    with connection() as conn:
        return read_run(conn, scope, run_id)


def read_run(conn: Connection, scope: ProjectScope, run_id: str) -> PredictionRunOut:
    chosen = (prediction_run.c.id == run_id, prediction_run.c.project_id == scope.project_id)
    row = conn.execute(_RUNS.where(*chosen)).mappings().first()
    if row is None:
        raise NotFound("Prediction run not found", run_id=run_id)
    return _run(row)


def require_runs(conn: Connection, scope: ProjectScope, run_ids: Collection[str | None]) -> None:
    """Refuse to store what names a run of another project, or one that does not exist."""
    named = {run_id for run_id in run_ids if run_id is not None}
    if not named:
        return
    ours = (prediction_run.c.id.in_(named), prediction_run.c.project_id == scope.project_id)
    unknown = named.difference(conn.execute(select(prediction_run.c.id).where(*ours)).scalars())
    if unknown:
        raise NotFound("Prediction run not found", run_id=min(unknown))


def run_exists(scope: ProjectScope, run_id: str) -> bool:
    chosen = (prediction_run.c.id == run_id, prediction_run.c.project_id == scope.project_id)
    with connection() as conn:
        return conn.execute(select(prediction_run.c.id).where(*chosen)).first() is not None


def list_runs(
    scope: ProjectScope, *, task_id: int | None = None, kind: RunKind | None = None, limit: int
) -> list[PredictionRunOut]:
    """The newest first."""
    chosen = [prediction_run.c.project_id == scope.project_id]
    if task_id is not None:
        chosen.append(prediction_run.c.task_id == task_id)
    if kind is not None:
        chosen.append(prediction_run.c.kind == kind)
    newest_first = (prediction_run.c.created_at.desc(), prediction_run.c.id.desc())
    with connection() as conn:
        rows = conn.execute(_RUNS.where(*chosen).order_by(*newest_first).limit(limit)).mappings()
        return [_run(row) for row in rows]


def _run(row: RowMapping) -> PredictionRunOut:
    first, last = row["first_name"], row["last_name"]
    return PredictionRunOut(
        id=row["id"],
        task=row["task_key"],
        kind=row["kind"],
        model=_without_folders(row["model"] or "", row["kind"]),
        version=row["version"],
        parameters={
            name: _without_folders(value, row["kind"])
            if isinstance(value, str) and name.endswith("model")
            else value
            for name, value in _load(row["parameters"]).items()
        },
        origin=row["origin"],
        created_by=row["created_by"],
        created_by_name=f"{first} {last}".strip() if first or last else None,
        created_at=row["created_at"],
        image_count=row["image_count"],
        prediction_count=row["prediction_count"],
        by_class=_load_counts(row["by_class"]),
    )


def _without_folders(model: str, kind: RunKind) -> str:
    """A weight file by its name: every member reads this, and the folders are the server's.

    The row keeps the path. A name with a slash in it, ``facebook/sam2-hiera-large`` say, is left alone.
    """
    path = Path(model)
    ours = kind in ("preannotate", "detect", "track") and path.suffix == ".pt"
    return path.name if ours or path.is_absolute() or model.startswith("~") else model


def _load(stored: str | None) -> dict[str, JsonValue]:
    """A stored JSON object; a missing or broken one reads as empty."""
    try:
        found = json.loads(stored or "{}")
    except json.JSONDecodeError:
        return {}
    return found if isinstance(found, dict) else {}


def _load_counts(stored: str | None) -> dict[str, int]:
    return {label: int(count) for label, count in _load(stored).items() if isinstance(count, (int, float))}


def _dump_counts(counts: Mapping[str, int]) -> str | None:
    return json.dumps(dict(counts), sort_keys=True) if counts else None
