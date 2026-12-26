"""What the rules of one filter name -- tasks, classes, fields, columns, people -- each read at most once."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import cached_property

from pydantic import JsonValue

from visiofirm.core.fields import AttributeDef
from visiofirm.db.columns.definitions import list_columns
from visiofirm.db.columns.items import ItemKind
from visiofirm.db.engine import connection
from visiofirm.db.filters.attributes import by_key, class_attributes
from visiofirm.db.project_schema import stored_document_fields
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.users import get_account_store
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.labels import ProjectColumnOut


class Lookups:
    def __init__(self, repo: ProjectRepository, items: ItemKind = "image") -> None:
        self.repo = repo
        self.items = items  # whose columns the rules read

    @cached_property
    def _tasks(self) -> dict[str, int]:
        return {task.key: task.task_id for task in self.repo.tasks.all(archived=True)}

    @cached_property
    def fields(self) -> dict[str, AttributeDef]:
        with connection() as conn:
            fields, _weights = stored_document_fields(conn, self.repo.project_id)
        return {defn.key: defn for defn in fields}

    @cached_property
    def _columns(self) -> dict[str, ProjectColumnOut]:
        return {column.key: column for column in list_columns(self.repo.project_scope)}

    @cached_property
    def _classes(self) -> Mapping[int, Mapping[str, list[AttributeDef]]]:
        with connection() as conn:
            return class_attributes(conn, self.repo.project_scope)

    def task_id(self, key: str | None) -> int | None:
        """The task a rule is narrowed to, archived or not; ``None`` when it names none."""
        if not key:
            return None
        if key not in self._tasks:
            raise ValidationFailed("Unknown task", task=key)
        return self._tasks[key]

    def attributes(self, task_id: int | None, class_name: str | None) -> dict[str, list[AttributeDef]]:
        """How the project's classes define each attribute; only this task's, and only this class."""
        by_task = self._classes if task_id is None else {task_id: self._classes.get(task_id, {})}
        if class_name is None:
            return by_key(by_task.values())
        chosen = [{class_name: classes[class_name]} for classes in by_task.values() if class_name in classes]
        if not chosen:
            raise ValidationFailed("Unknown class", **{"class": class_name})
        return by_key(chosen)

    def column(self, key: str) -> ProjectColumnOut:
        column = self._columns.get(key)
        if column is None:
            raise ValidationFailed("Unknown column filter", column=key)
        if not column.filterable:
            raise ValidationFailed("This column is not filterable", column=key)
        return column

    def user_ids(self, people: Sequence[JsonValue]) -> tuple[int, ...]:
        """Each by username or email, in either case, or by id."""
        return tuple(_user_id(who) for who in people)


def _user_id(who: JsonValue) -> int:
    if isinstance(who, bool) or not isinstance(who, (int, str)) or (isinstance(who, str) and not who.strip()):
        raise ValidationFailed("A person is a username or user id", value=who)
    store = get_account_store()
    found = store.by_id(who) if isinstance(who, int) else store.by_name(who.strip())
    if found is None:
        raise ValidationFailed("Unknown user", user=who)
    return found.id
