"""The tasks and classes that the objects of a version are of."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from visiofirm.annotypes import ProjectTask, all_types
from visiofirm.core.fields import (
    ClassSchema,
    dump_attribute_schema,
    load_attribute_schema,
)
from visiofirm.core.skeletons import dump_skeleton, load_skeleton
from visiofirm.core.versions import Content, Manifest, StoredClass, StoredTask
from visiofirm.db.repository import ProjectRepository

Schemas = dict[str, ClassSchema]


@dataclass(frozen=True, slots=True)
class VersionTasks:
    tasks: list[ProjectTask]
    classes: dict[int, Schemas]  # by task id, in the order that numbers them


def tasks_now(repo: ProjectRepository, *, archived: bool = False) -> VersionTasks:
    return VersionTasks(repo.tasks.all(archived=archived), repo.classes.schemas_by_task())


def packed(images: dict[str, str], held: VersionTasks) -> bytes:
    """What a commit stores: the hash of each image's objects, and the tasks with their classes."""
    return Manifest(
        images=images, tasks=[_stored(task, held.classes.get(task.task_id, {})) for task in held.tasks]
    ).pack()


def _stored(task: ProjectTask, schemas: Schemas) -> StoredTask:
    classes = [
        StoredClass(
            name=name,
            attributes=dump_attribute_schema(schema.attributes),
            skeleton=dump_skeleton(schema.skeleton),
            hotkey=schema.hotkey,
        )
        for name, schema in schemas.items()
    ]
    return StoredTask(
        id=task.task_id,
        key=task.key,
        name=task.name,
        type=task.type_key,
        version=task.type_version,
        config=task.config,
        position=task.position,
        classes=classes,
    )


def unpacked(stored: Sequence[StoredTask]) -> VersionTasks:
    tasks = [
        ProjectTask(t.id, t.key, t.name, t.type, t.version, t.config, position=t.position) for t in stored
    ]
    classes = {
        t.id: {
            c.name: ClassSchema(
                c.name, tuple(load_attribute_schema(c.attributes)), load_skeleton(c.skeleton), c.hotkey
            )
            for c in t.classes
        }
        for t in stored
    }
    return VersionTasks(tasks, classes)


def with_labels(schemas: Schemas, labels: Iterable[str]) -> Schemas:
    """The classes, then by name those of ``labels`` that are not among them."""
    return schemas | {name: ClassSchema(name) for name in sorted(set(labels) - schemas.keys())}


def completed(
    held: VersionTasks, contents: Iterable[Content], sources: Sequence[VersionTasks]
) -> VersionTasks:
    """``held``, then what the objects in ``contents`` name and it lacks, as the first of ``sources`` has it."""
    kinds: dict[int, dict[str, str]] = {}
    for content in contents:
        for item in content:
            kinds.setdefault(int(str(item["task"])), {})[str(item["label"])] = str(item["kind"])
    tasks, classes = list(held.tasks), dict(held.classes)
    for task_id in sorted(kinds.keys() - {task.task_id for task in tasks}):
        found = ((source, task) for source in sources for task in source.tasks if task.task_id == task_id)
        source, task = next(found, (None, _removed(task_id, kinds[task_id])))
        tasks.append(replace(task, archived=False))
        classes[task_id] = source.classes.get(task_id, {}) if source else {}
    for task_id, labels in kinds.items():
        schemas = dict(classes.get(task_id, {}))
        for source in sources:
            theirs = source.classes.get(task_id, {})
            schemas |= {
                name: schema for name, schema in theirs.items() if name in labels.keys() - schemas.keys()
            }
        classes[task_id] = with_labels(schemas, labels)
    return VersionTasks(tasks, classes)


def _removed(task_id: int, kinds: Mapping[str, str]) -> ProjectTask:
    """A stand-in for a task deleted since: its objects tell its type, and nothing its name."""
    kind = next(iter(kinds.values()))
    type_key = next(found.key for found in all_types() if found.kind == kind)
    return ProjectTask(task_id, f"task-{task_id}", f"Task {task_id}", type_key, position=task_id)
