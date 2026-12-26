# Written by tools/sync_sdk.py from visiofirm/sdk/_async/tasks.py: edit that file, then run the script again.
"""A project's tasks: ``project.tasks``."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING

from pydantic import JsonValue

from visiofirm.schemas.classes import TaskCreate, TaskOut, TaskUpdate
from visiofirm.sdk.models import many, one

if TYPE_CHECKING:
    from visiofirm.sdk._sync.projects.project import Project


class Tasks:
    """A project's tasks, what each asks of its annotators: ``project.tasks``."""

    def __init__(self, project: Project) -> None:
        self.project = project
        self.client = project.client

    def list(self, *, archived: bool = False) -> list[TaskOut]:
        """In their order, each with its type, options and classes; a preset has one."""
        found = self.client._call(
            "GET", "/projects/{name}/tasks", self.project._path(), params={"archived": archived}
        )
        return many(TaskOut, found)

    def add(
        self,
        key: str,
        type: str,
        *,
        name: str | None = None,
        classes: Iterable[str] = (),
        config: Mapping[str, JsonValue] | None = None,
    ) -> TaskOut:
        """Add a task of an annotation type (see :meth:`Client.annotation_types`), e.g.
        ``project.tasks.add("weather", "classification", classes=["sunny", "rain"])``."""
        body = TaskCreate(key=key, type=type, name=name, classes=list(classes), config=dict(config or {}))
        found = self.client._call(
            "POST", "/projects/{name}/tasks", self.project._path(), json=body.model_dump(mode="json")
        )
        return one(TaskOut, found)

    def update(self, key: str, **changes: JsonValue) -> TaskOut:
        """Change ``name``, ``config`` or ``position``, or set ``archived``."""
        body = TaskUpdate.model_validate(changes).model_dump(mode="json", exclude_unset=True)
        found = self.client._call(
            "PATCH", "/projects/{name}/tasks/{key}", self.project._path(key=key), json=body
        )
        return one(TaskOut, found)

    def remove(self, key: str, *, archive: bool = False) -> TaskOut | None:
        """Delete an empty task. One holding annotations raises Conflict, with what it holds,
        unless ``archive``: then it is archived, its work kept, and returned."""
        found = self.client._call(
            "DELETE", "/projects/{name}/tasks/{key}", self.project._path(key=key), params={"archive": archive}
        )
        return one(TaskOut, found) if found else None
