"""A project's annotation tasks: adding, changing and retiring them.

The REST routes, the SDK and the assistant's tools all go through here, so
the rules hold everywhere:

* a task's type must serve the project's media;
* a project holds several tasks only where every one of their types can share
  it (boxes, rotated boxes, polygons and image classes, on images, in 2.0);
* a task's options are checked against its type's ``config`` model;
* a task that holds annotations is archived rather than deleted.
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from pydantic import ValidationError

from visiofirm import events
from visiofirm.annotypes import AnnotationType, all_types, get_type
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Media, ProjectTask
from visiofirm.errors import Conflict, ValidationFailed
from visiofirm.schemas import AnnotationTypeOut, ClassSchemaOut, TaskCreate, TaskOut, TaskUpdate
from visiofirm.services.class_schema import schema_out


def type_out(kind: AnnotationType) -> AnnotationTypeOut:
    from visiofirm.annotypes.builtin import BUILTIN_TYPES

    return AnnotationTypeOut(
        key=kind.key,
        version=kind.version,
        label=kind.label,
        icon=kind.icon,
        media=sorted(kind.media),
        scope=kind.scope,
        geometry_schema=kind.geometry.model_json_schema(),
        config_schema=kind.config.model_json_schema(),
        agreement=kind.agreement.name if kind.agreement else None,
        export_formats={name: sorted(exporter.media) for name, exporter in kind.exporters.items()},
        import_formats=sorted(kind.importers),
        preannotators=list(kind.preannotators),
        interpolates=kind.interpolates,
        shares=sorted(kind.shares),
        builtin=bool(getattr(kind, "builtin", False)) or any(kind is builtin for builtin in BUILTIN_TYPES),
    )


def annotation_types() -> list[AnnotationTypeOut]:
    return [type_out(kind) for kind in all_types()]


def task_out(
    task: ProjectTask,
    classes: list[str],
    schemas: dict[str, ClassSchemaOut] | None = None,
) -> TaskOut:
    return TaskOut(
        id=task.task_id,
        key=task.key,
        name=task.name,
        type=task.type_key,
        type_version=task.type_version,
        config=json.loads(task.config),
        position=task.position,
        archived=task.archived,
        classes=classes,
        class_schemas=schemas or {},
    )


def _one(repo: ProjectRepository, task: ProjectTask) -> TaskOut:
    bound = repo.for_task(task)
    schemas = {name: schema_out(schema) for name, schema in bound.class_schemas().items()}
    return task_out(task, bound.classes(), schemas)


def list_tasks(repo: ProjectRepository, *, archived: bool = False) -> list[TaskOut]:
    classes = repo.classes_by_task()
    schemas = repo.class_schemas_by_task()
    return [
        task_out(
            task,
            classes.get(task.task_id, []),
            {name: schema_out(schema) for name, schema in schemas.get(task.task_id, {}).items()},
        )
        for task in repo.tasks(archived=archived)
    ]


def _options(kind: AnnotationType, config: dict[str, object]) -> str:
    try:
        return kind.config.model_validate(config).model_dump_json()
    except ValidationError as exc:
        raise ValidationFailed(
            "These options do not suit this annotation type", type=kind.key, errors=exc.errors()
        ) from None


def check_combination(media: Media, kinds: list[AnnotationType]) -> None:
    """Refuse a type the media cannot hold, or a mix of types that cannot share a project yet."""
    for kind in kinds:
        if media not in kind.media:
            raise ValidationFailed(
                f"{kind.label} tasks are not available for {media} projects", type=kind.key
            )
    if len(kinds) > 1:
        if media == "video":
            shapes = [kind.key for kind in kinds if kind.key in ("box", "polygon", "obb")]
            if len(shapes) > 1:
                raise ValidationFailed(
                    "A video project takes one shape task beside its other tasks", types=shapes, media=media
                )
        alone = [kind.key for kind in kinds if media not in kind.shares]
        if alone:
            raise ValidationFailed(
                "These annotation types keep a project of their own for now", types=alone, media=media
            )


def add_task(repo: ProjectRepository, body: TaskCreate) -> TaskOut:
    kind = get_type(body.type)
    current = [task.type for task in repo.tasks()]
    check_combination(repo.setup_type.media, [*current, kind])
    _check_keys(repo, kind.key)
    task = repo.add_task(body.key, kind.key, body.name or kind.label, _options(kind, body.config))
    repo.for_task(task).add_classes(body.classes, record=False)
    events.emit("task.added", project_id=repo.project_id, target=task.key, type=kind.key)
    _bump(repo, f"task added: {task.key}")
    return _one(repo, task)


def update_task(repo: ProjectRepository, key: str, body: TaskUpdate) -> TaskOut:
    task = repo.task_named(key)
    if body.archived is not None and body.archived != task.archived:
        if not body.archived:
            check_combination(repo.setup_type.media, [*(t.type for t in repo.tasks()), task.type])
            _check_keys(repo, task.type_key)
        repo.archive_task(key, body.archived)
    config = None if body.config is None else _options(task.type, body.config)
    task = repo.update_task(key, name=body.name, config=config, position=body.position)
    events.emit("task.updated", project_id=repo.project_id, target=key)
    _bump(repo, f"task updated: {key}")
    return _one(repo, task)


def holds_work(usage: Mapping[str, int]) -> bool:
    """Whether a task's usage counts anything a deletion would lose."""
    return any(usage[key] for key in ("annotations", "predictions", "set_objects", "timeline_items"))


def remove_task(repo: ProjectRepository, key: str, *, archive: bool = False) -> TaskOut | None:
    """Delete an empty task. One holding annotations is refused (409, with what it holds)
    unless ``archive``, which hides it and keeps its work; it then returns the archived task."""
    usage = repo.task_usage(key)
    if holds_work(usage) and not archive:
        raise Conflict("This task holds annotations: archive it instead (archive=true)", task=key, **usage)
    if holds_work(usage):
        task = repo.archive_task(key)
        events.emit("task.archived", project_id=repo.project_id, target=key)
        _bump(repo, f"task archived: {key}")
        return _one(repo, task)
    if len(repo.tasks()) == 1 and not repo.task_named(key).archived:
        raise ValidationFailed("A project keeps at least one task", task=key)
    repo.remove_task(key)
    events.emit("task.removed", project_id=repo.project_id, target=key)
    _bump(repo, f"task removed: {key}")
    return None


def _check_keys(repo: ProjectRepository, type_key: str) -> None:
    """Refuse a task whose editor keys a class already has: a video has every task in hand at once."""
    from visiofirm.schema.document import TaskDoc
    from visiofirm.schema.hotkeys import check_class_hotkeys
    from visiofirm.schema.service import build_document

    stored = build_document(repo)
    tasks = [*stored.tasks, TaskDoc(key="new", type=type_key)]
    check_class_hotkeys(stored.model_copy(update={"tasks": tasks}), repo.setup_type.media, stored=stored)


def _bump(repo: ProjectRepository, note: str) -> None:
    from visiofirm.schema.service import record_change

    record_change(repo, note=note)
