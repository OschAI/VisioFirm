"""Prediction runs: one row per write of model, agent or import predictions.

A run records the model and its version, the parameters, who ran it and when,
and the counts it produced. Every prediction carries ``annotation.run_id`` so
the editor's prediction filter, custom columns, Compare and evaluation can
pick one run apart from another.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping, Sequence
from importlib import metadata
from typing import Any

from pydantic import JsonValue
from sqlalchemy import Connection, select, update

from visiofirm.actor import Actor
from visiofirm.actor import current as current_actor
from visiofirm.db.engine import connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import _now, prediction_run, project_task, users
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas import PredictionRunOut, RunKind

# How each origin is labelled when the caller did not say what kind of run it was.
_ORIGIN_KIND: dict[str, RunKind] = {
    "human": "manual",
    "import": "import",
}


def new_run_id() -> str:
    return uuid.uuid4().hex


def _load_map(raw: str | None) -> dict[str, JsonValue]:
    if not raw:
        return {}
    try:
        found = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}
    return found if isinstance(found, dict) else {}


def _model_out(row: Mapping[str, Any]) -> PredictionRunOut:
    from visiofirm.db.tables import as_utc

    by_class_raw = _load_map(row["by_class"])
    by_class = {str(k): int(v) for k, v in by_class_raw.items() if isinstance(v, (int, float))}
    first, last = row.get("first_name"), row.get("last_name")
    creator = f"{first} {last}".strip() if first or last else None
    return PredictionRunOut(
        id=row["id"],
        task=row.get("task_key"),
        kind=row["kind"],
        model=row["model"] or "",
        version=row["version"],
        parameters=_load_map(row["parameters"]),
        origin=row["origin"],
        created_by=row["created_by"],
        created_by_name=creator,
        created_at=as_utc(row["created_at"]),
        image_count=int(row["image_count"] or 0),
        prediction_count=int(row["prediction_count"] or 0),
        by_class=by_class,
    )


_SELECT = (
    select(
        prediction_run,
        project_task.c.key.label("task_key"),
        users.c.first_name,
        users.c.last_name,
    )
    .outerjoin(project_task, project_task.c.id == prediction_run.c.task_id)
    .outerjoin(users, users.c.id == prediction_run.c.created_by)
)


def create_run_conn(
    conn: Connection,
    repo: ProjectRepository,
    *,
    kind: RunKind,
    model: str = "",
    version: str | None = None,
    parameters: Mapping[str, JsonValue] | None = None,
    origin: str | None = None,
    task_id: int | None = None,
    user_id: int | None = None,
    image_count: int = 0,
    prediction_count: int = 0,
    by_class: Mapping[str, int] | None = None,
    run_id: str | None = None,
) -> str:
    """Insert a run row on an open connection; returns its id."""
    if kind not in ("preannotate", "detect", "track", "agent", "import", "manual"):
        raise ValidationFailed("Unknown run kind", kind=kind)
    chosen = run_id or new_run_id()
    who = current_actor()
    creator = user_id if user_id is not None else who.user_id
    params = dict(parameters or {})
    classes = dict(by_class or {})
    if version is None:
        version = library_version(model)
    conn.execute(
        prediction_run.insert().values(
            id=chosen,
            project_id=repo.project_id,
            task_id=task_id,
            kind=kind,
            model=model or "",
            version=version,
            parameters=json.dumps(params, sort_keys=True, separators=(",", ":")),
            origin=origin,
            created_by=creator,
            created_at=_now(),
            image_count=image_count,
            prediction_count=prediction_count,
            by_class=json.dumps(dict(sorted(classes.items())), sort_keys=True) if classes else None,
        )
    )
    return chosen


def create_run(
    repo: ProjectRepository,
    *,
    kind: RunKind,
    model: str = "",
    version: str | None = None,
    parameters: Mapping[str, JsonValue] | None = None,
    origin: str | None = None,
    task_id: int | None = None,
    user_id: int | None = None,
    image_count: int = 0,
    prediction_count: int = 0,
    by_class: Mapping[str, int] | None = None,
    run_id: str | None = None,
) -> PredictionRunOut:
    """Record a prediction run; its id is attached to the predictions it writes."""
    if task_id is None:
        try:
            task_id = repo.task.task_id
        except ValidationFailed:
            task_id = None
    with transaction() as conn:
        chosen = create_run_conn(
            conn,
            repo,
            kind=kind,
            model=model,
            version=version,
            parameters=parameters,
            origin=origin,
            task_id=task_id,
            user_id=user_id,
            image_count=image_count,
            prediction_count=prediction_count,
            by_class=by_class,
            run_id=run_id,
        )
        row = conn.execute(_SELECT.where(prediction_run.c.id == chosen)).mappings().one()
    return _model_out(row)


def adjust_run_counts_conn(
    conn: Connection,
    project_id: int,
    run_id: str,
    *,
    labels: Mapping[str, int],
    image_delta: int = 0,
) -> None:
    """Add (or subtract) one write's labels and images from a run's stored counts."""
    if not run_id or (not labels and not image_delta):
        return
    row = (
        conn.execute(
            select(prediction_run).where(
                prediction_run.c.id == run_id, prediction_run.c.project_id == project_id
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return
    by_class = _load_map(row["by_class"])
    for label, change in labels.items():
        count = int(by_class.get(label, 0)) + int(change)
        if count > 0:
            by_class[label] = count
        else:
            by_class.pop(label, None)
    count_delta = sum(int(change) for change in labels.values())
    conn.execute(
        update(prediction_run)
        .where(prediction_run.c.id == run_id)
        .values(
            image_count=max(0, int(row["image_count"]) + image_delta),
            prediction_count=max(0, int(row["prediction_count"]) + count_delta),
            by_class=json.dumps(dict(sorted(by_class.items())), sort_keys=True) if by_class else None,
        )
    )


def get_run(repo: ProjectRepository, run_id: str) -> PredictionRunOut:
    with connection() as conn:
        row = (
            conn.execute(
                _SELECT.where(prediction_run.c.id == run_id, prediction_run.c.project_id == repo.project_id)
            )
            .mappings()
            .first()
        )
    if row is None:
        raise NotFound("Prediction run not found", run_id=run_id)
    return _model_out(row)


def require_run(repo: ProjectRepository, run_id: str) -> str:
    """The run's id, if it belongs to this project; NotFound otherwise."""
    get_run(repo, run_id)
    return run_id


def list_runs(
    repo: ProjectRepository,
    *,
    task: str | None = None,
    kind: str | None = None,
    limit: int = 100,
) -> list[PredictionRunOut]:
    statement = _SELECT.where(prediction_run.c.project_id == repo.project_id)
    if task is not None:
        keys = {t.key for t in repo.tasks()}
        if task not in keys:
            raise ValidationFailed("Not a task of this project", task=task, tasks=sorted(keys))
        task_id = next(t.task_id for t in repo.tasks() if t.key == task)
        statement = statement.where(prediction_run.c.task_id == task_id)
    if kind is not None:
        if kind not in ("preannotate", "detect", "track", "agent", "import", "manual"):
            raise ValidationFailed("Unknown run kind", kind=kind)
        statement = statement.where(prediction_run.c.kind == kind)
    statement = statement.order_by(prediction_run.c.created_at.desc(), prediction_run.c.id.desc()).limit(
        max(1, min(int(limit), 500))
    )
    with connection() as conn:
        rows = conn.execute(statement).mappings().all()
    return [_model_out(row) for row in rows]


def known_run_ids(repo: ProjectRepository) -> set[str]:
    with connection() as conn:
        return set(
            conn.execute(
                select(prediction_run.c.id).where(prediction_run.c.project_id == repo.project_id)
            ).scalars()
        )


def library_version(model: str) -> str | None:
    """The version of the runtime behind a model name, when the package is installed."""
    name = model.lower().replace("_", "-")
    package: str | None = None
    if "yolo" in name or "ultralytics" in name:
        package = "ultralytics"
    elif "rapidocr" in name:
        package = "rapidocr"
    elif "doctr" in name:
        package = "python-doctr"
    elif any(part in name for part in ("sam", "clip", "grounding-dino", "rtdetr", "upernet", "segformer")):
        package = "transformers"
    if package is None:
        return None
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def _model_from_origin(origin: str) -> str:
    if origin.startswith("model:"):
        return origin.split(":", 1)[1] or "model"
    if origin.startswith("agent:"):
        return "agent"
    if origin.startswith("tracker:"):
        return origin.split(":", 1)[1] or "tracker"
    if origin in ("import", "human", ""):
        return "manual" if origin == "human" else origin or "manual"
    return origin


def infer_kind(origin: str, actor: Actor | None = None) -> RunKind:
    """The run kind for a prediction write that only named its origin."""
    who = actor or current_actor()
    if who.is_agent or who.kind == "agent" or origin.startswith("agent:"):
        return "agent"
    if origin.startswith("tracker:"):
        return "track"
    if origin in _ORIGIN_KIND:
        return _ORIGIN_KIND[origin]
    if origin.startswith("model:"):
        return "manual"
    return "manual"


def create_import_run(
    repo: ProjectRepository,
    pending: Mapping[int, Sequence[Any]],
    *,
    model: str,
    source: str = "",
) -> PredictionRunOut:
    """Record a dataset import with the exact item and annotation counts it brought in."""
    by_class: dict[str, int] = {}
    total = 0
    for items in pending.values():
        for item in items:
            total += 1
            label = str(getattr(item, "label", ""))
            by_class[label] = by_class.get(label, 0) + 1
    try:
        version = metadata.version("visiofirm")
    except metadata.PackageNotFoundError:
        version = None
    return create_run(
        repo,
        kind="import",
        model=model,
        version=version,
        parameters={"source": source} if source else {},
        origin="import",
        task_id=repo.task.task_id,
        image_count=len(pending),
        prediction_count=total,
        by_class=by_class,
    )


def infer_model(origin: str, actor: Actor | None = None) -> str:
    if origin.startswith("agent:") or (actor or current_actor()).is_agent:
        return "agent"
    return _model_from_origin(origin)


def task_id_of(annotations: Sequence[Any], repo: ProjectRepository) -> int | None:
    """The task a write filled: the proposals' task, else the project's first task."""
    for annotation in annotations:
        tid = getattr(annotation, "task_id", None)
        if tid is not None:
            return int(tid)
    try:
        return repo.task.task_id
    except ValidationFailed:
        return None


def record_write(
    repo: ProjectRepository,
    annotations: Sequence[Any],
    *,
    origin: str | None = None,
    kind: RunKind | None = None,
    model: str | None = None,
    version: str | None = None,
    parameters: Mapping[str, JsonValue] | None = None,
) -> PredictionRunOut:
    """Record the run behind a prediction write that did not name one."""
    who = current_actor()
    chosen_origin = origin or who.origin
    if chosen_origin == "human":
        chosen_origin = "model:manual"
    run_kind: RunKind = kind or infer_kind(chosen_origin, who)
    return create_run(
        repo,
        kind=run_kind,
        model=model if model is not None else infer_model(chosen_origin, who),
        version=version,
        parameters=parameters or {},
        origin=chosen_origin,
        task_id=task_id_of(annotations, repo),
        user_id=who.user_id,
    )
