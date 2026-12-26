"""Rules on the attributes of an image's objects, which each class defines for itself."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import Connection, and_, false, or_, select
from sqlalchemy.sql import ColumnElement

from visiofirm.core.fields import AttributeDef, load_attribute_schema
from visiofirm.db.engine import get_engine
from visiofirm.db.field_conditions import attribute_conditions
from visiofirm.db.filters.json_values import json_value
from visiofirm.db.filters.objects import has_object
from visiofirm.db.tables import annotation, project_class

if TYPE_CHECKING:
    from visiofirm.db.scope import ProjectScope


@dataclass(frozen=True, slots=True)
class HasAttribute:
    """An object has a value for ``key``: one that reads as one of ``texts``, or any when that is ``None``."""

    key: str
    texts: tuple[str, ...] | None
    # How the classes define it: the texts are read as each of these types that they fit.
    definitions: tuple[AttributeDef, ...]
    class_name: str | None = None
    task_id: int | None = None

    def condition(self, scope: ProjectScope) -> ColumnElement[bool]:
        stored = annotation.c.attributes
        if self.texts is None:
            found = and_(stored.is_not(None), json_value(stored, self.key).present())
        else:
            dialect, by_key = get_engine().dialect.name, {self.key: self.definitions}
            found = or_(
                false(),
                *(
                    and_(*attribute_conditions(stored, [(self.key, text)], by_key, dialect))
                    for text in self.texts
                ),
            )
        of_class = [annotation.c.label == self.class_name] if self.class_name is not None else []
        return has_object(scope, found, *of_class, task_id=self.task_id)


def class_attributes(conn: Connection, scope: ProjectScope) -> dict[int, dict[str, list[AttributeDef]]]:
    """The attributes of each class by task id, archived tasks' too; of the bound task alone if there is one."""
    of_project = project_class.c.project_id == scope.project_id
    rows = conn.execute(
        select(project_class.c.task_id, project_class.c.name, project_class.c.attributes)
        .where(of_project)
        .order_by(project_class.c.position, project_class.c.id)
    )
    found: dict[int, dict[str, list[AttributeDef]]] = {}
    for task_id, name, attributes in rows:
        if scope.bound_task is None or task_id == scope.bound_task.task_id:
            found.setdefault(task_id, {})[name] = load_attribute_schema(attributes)
    return found


def by_key(classes: Iterable[Mapping[str, list[AttributeDef]]]) -> dict[str, list[AttributeDef]]:
    """How these classes define each attribute, by its key."""
    found: dict[str, list[AttributeDef]] = {}
    for attributes in (attributes for each in classes for attributes in each.values()):
        for defn in attributes:
            found.setdefault(defn.key, []).append(defn)
    return found
