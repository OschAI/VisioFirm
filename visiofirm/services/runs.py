"""Prediction runs as the services record them: one per write of model, agent or import predictions.

A run says the model and its version, the parameters, who ran it and when, and the
counts it produced. Every prediction carries ``annotation.run_id`` so the editor's
prediction filter, custom columns, Compare and evaluation can pick one run apart
from another. The rows themselves are :mod:`visiofirm.db.runs`'s.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from importlib import metadata
from typing import get_args

from pydantic import JsonValue

from visiofirm.core.actor import Actor
from visiofirm.core.actor import current as current_actor
from visiofirm.db import runs as stored_runs
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.runs import NewRun
from visiofirm.domain import Annotation
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schemas.runs import PredictionRunOut, RunKind

_KINDS: dict[str, RunKind] = {kind: kind for kind in get_args(RunKind)}


def _known_kind(kind: str) -> RunKind:
    if kind not in _KINDS:
        raise ValidationFailed("Unknown run kind", kind=kind)
    return _KINDS[kind]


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
) -> PredictionRunOut:
    """Record a prediction run; its id is attached to the predictions it writes."""
    run = NewRun(
        kind=_known_kind(kind),
        model=model,
        version=version if version is not None else library_version(model),
        parameters=parameters or {},
        origin=origin,
        task_id=task_id if task_id is not None else first_task_id(repo),
        user_id=user_id if user_id is not None else current_actor().user_id,
        image_count=image_count,
        prediction_count=prediction_count,
        by_class=by_class or {},
    )
    with transaction() as conn:
        run_id = stored_runs.add_run(conn, repo.project_scope, run)
        return stored_runs.read_run(conn, repo.project_scope, run_id)


def first_task_id(repo: ProjectRepository) -> int | None:
    """The task a run fills when nothing names one; none in a project without tasks."""
    try:
        return repo.tasks.current().task_id
    except ValidationFailed:
        return None


def list_runs(
    repo: ProjectRepository, *, task: str | None = None, kind: str | None = None, limit: int = 100
) -> list[PredictionRunOut]:
    task_id = None
    if task is not None:
        by_key = {t.key: t.task_id for t in repo.tasks.all()}
        if task not in by_key:
            raise ValidationFailed("Not a task of this project", task=task, tasks=sorted(by_key))
        task_id = by_key[task]
    return stored_runs.list_runs(
        repo.project_scope,
        task_id=task_id,
        kind=None if kind is None else _known_kind(kind),
        limit=max(1, min(int(limit), 500)),
    )


# Parts of the names of the models that run on transformers.
_TRANSFORMERS = ("sam", "clip", "grounding-dino", "rtdetr", "eomt", "upernet", "segformer")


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
    elif any(part in name for part in _TRANSFORMERS):
        package = "transformers"
    if package is None:
        return None
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def infer_model(origin: str, actor: Actor | None = None) -> str:
    """The model's name for a prediction write that only named its origin."""
    source, colon, name = origin.partition(":")
    if origin.startswith("agent:") or (actor or current_actor()).is_agent:
        return "agent"
    if colon and source in ("model", "tracker"):
        return name or source
    return "manual" if origin == "human" else origin or "manual"


def infer_kind(origin: str, actor: Actor | None = None) -> RunKind:
    """The run kind for a prediction write that only named its origin."""
    if origin.startswith("agent:") or (actor or current_actor()).is_agent:
        return "agent"
    if origin.startswith("tracker:"):
        return "track"
    return "import" if origin == "import" else "manual"


def create_import_run(
    repo: ProjectRepository,
    pending: Mapping[int, Sequence[Annotation]],
    *,
    model: str,
    source: str = "",
) -> PredictionRunOut:
    """Record a dataset import with the exact item and annotation counts it brought in."""
    labels = Counter(item.label for items in pending.values() for item in items)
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
        task_id=repo.tasks.current().task_id,
        image_count=len(pending),
        prediction_count=labels.total(),
        by_class=labels,
    )


def is_there(repo: ProjectRepository, run_id: str) -> bool:
    try:
        stored_runs.get_run(repo.project_scope, run_id)
    except NotFound:
        return False
    return True


def add_to_import_run(
    repo: ProjectRepository, run_id: str, pending: Mapping[int, Sequence[Annotation]]
) -> None:
    """Count more items and annotations of the same import."""
    labels = Counter(item.label for items in pending.values() for item in items)
    with transaction() as conn:
        stored_runs.add_to_counts(conn, repo.project_scope, run_id, labels=labels, images=len(pending))


def record_write(
    repo: ProjectRepository,
    annotations: Sequence[Annotation],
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
    return create_run(
        repo,
        kind=kind or infer_kind(chosen_origin, who),
        model=model if model is not None else infer_model(chosen_origin, who),
        version=version,
        parameters=parameters or {},
        origin=chosen_origin,
        # The proposals' task, else the project's first.
        task_id=next((a.task_id for a in annotations if a.task_id is not None), None),
        user_id=who.user_id,
    )
