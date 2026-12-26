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
from visiofirm.annotypes import AnnotationType, ExportSource, ProjectTask, all_types, get_type, is_builtin
from visiofirm.annotypes.formats import formats_of
from visiofirm.db.class_guard import ClassEdit, ask
from visiofirm.db.engine import at_one_moment, connection
from visiofirm.db.project_schema import build_document, record_change
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tasks import holds_work
from visiofirm.domain import Media
from visiofirm.errors import ValidationFailed
from visiofirm.schema.document import TaskDoc
from visiofirm.schema.hotkeys import check_class_hotkeys
from visiofirm.schemas.classes import AnnotationTypeOut, ClassSchemaOut, TaskCreate, TaskOut, TaskUpdate
from visiofirm.services.class_schema import schema_out


def type_out(kind: AnnotationType) -> AnnotationTypeOut:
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
        export_formats=formats_of(kind),
        import_formats=sorted(kind.importers),
        preannotators=list(kind.preannotators),
        interpolates=kind.interpolates,
        shares=sorted(kind.shares),
        builtin=is_builtin(kind),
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
    schemas = {name: schema_out(schema) for name, schema in bound.classes.schemas().items()}
    return task_out(task, bound.classes.names(), schemas)


@at_one_moment()
def list_tasks(repo: ExportSource, *, archived: bool = False) -> list[TaskOut]:
    classes = repo.classes.names_by_task()
    schemas = repo.classes.schemas_by_task()
    return [
        task_out(
            task,
            classes.get(task.task_id, []),
            {name: schema_out(schema) for name, schema in schemas.get(task.task_id, {}).items()},
        )
        for task in repo.tasks.all(archived=archived)
    ]


def _options(kind: AnnotationType, config: Mapping[str, object]) -> str:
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
    with repo.project_scope.changing() as conn:
        current = [task.type for task in repo.tasks.all()]
        check_combination(repo.setup_type.media, [*current, kind])
        _check_keys(repo, kind.key)
        if body.classes:
            ask(repo.project_scope, lambda: [ClassEdit("add_task", task=body.key)])
        task = repo.tasks.add(body.key, kind.key, body.name or kind.label, _options(kind, body.config))
        repo.for_task(task).classes.add(body.classes, record=False)
        events.emit("task.added", project_id=repo.project_id, target=task.key, type=kind.key)
        record_change(conn, repo.project_scope, note=f"task added: {task.key}")
    return _one(repo, task)


def update_task(repo: ProjectRepository, key: str, body: TaskUpdate) -> TaskOut:
    with repo.project_scope.changing() as conn:
        task = repo.tasks.named(key)
        if body.archived is not None and body.archived != task.archived:
            if not body.archived:
                active = [other.type for other in repo.tasks.all()]
                check_combination(repo.setup_type.media, [*active, task.type])
                _check_keys(repo, task.type_key)
            repo.tasks.archive(key, body.archived)
        config = None if body.config is None else _options(task.type, body.config)
        task = repo.tasks.update(key, name=body.name, config=config, position=body.position)
        events.emit("task.updated", project_id=repo.project_id, target=key)
        record_change(conn, repo.project_scope, note=f"task updated: {key}")
    return _one(repo, task)


def remove_task(repo: ProjectRepository, key: str, *, archive: bool = False) -> TaskOut | None:
    """Delete an empty task. One holding annotations is refused (409, with what it holds)
    unless ``archive``, which hides it and keeps its work; it then returns the archived task."""
    with repo.project_scope.changing() as conn:
        kept = repo.tasks.archive(key) if archive and holds_work(repo.tasks.usage(key)) else None
        if kept is None:
            repo.tasks.remove(key)
        done = "removed" if kept is None else "archived"
        events.emit(f"task.{done}", project_id=repo.project_id, target=key)
        record_change(conn, repo.project_scope, note=f"task {done}: {key}")
    return None if kept is None else _one(repo, kept)


def _check_keys(repo: ProjectRepository, type_key: str) -> None:
    """Refuse a task whose editor keys a class already has: a video has every task in hand at once."""
    with connection() as conn:
        stored = build_document(conn, repo.project_scope)
    tasks = [*stored.tasks, TaskDoc(key="new", type=type_key)]
    check_class_hotkeys(stored.model_copy(update={"tasks": tasks}), repo.setup_type.media, stored=stored)
