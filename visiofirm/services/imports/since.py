"""What has become of a task's classes since the files of an import were read for them.

Others work on while an import is stored. A class is known by its row: a renamed one has another name by now.
Where that of an object is gone, its picture keeps the work that it has: the new would come without a part.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable
from dataclasses import replace

from visiofirm.core.fields import ClassSchema, dump_values, load_values, reconcile_values
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation
from visiofirm.services.imports.report import Report, named_together


class ClassesSince:
    """The classes of the repository's task as they are now, for good, and as they are at each :meth:`look`."""

    def __init__(self, repo: ProjectRepository) -> None:
        read = repo.classes.by_id()
        self.names = [schema.name for schema in read.values()]
        self.schemas = {schema.name: schema for schema in read.values()}
        self._ids = {schema.name: class_id for class_id, schema in read.items()}
        self._now = read
        self._was_active = _is_active(repo)
        self._is_open = True
        self._lost: Counter[str] = Counter()
        self._late: int | None = None  # objects that came once the task was gone
        self._kept: list[str] = []

    def look(self, repo: ProjectRepository) -> None:
        """Read them again, in a transaction that has the project: they stay so until it ends."""
        self._now = repo.classes.by_id()
        self._is_open = _is_active(repo) or not self._was_active

    def schema(self, name: str) -> ClassSchema | None:
        """The class that had this name when the files were read, as it is by now."""
        return self._now.get(self._ids.get(name, 0))

    def fitted(self, objects: Collection[Annotation]) -> list[Annotation] | None:
        """A picture's objects with their classes' names and attributes of now; None if one has no class any more."""
        if not self._is_open:
            self._late = (self._late or 0) + len(objects)
            return None
        gone = Counter(
            held.label for held in objects if held.label in self._ids and not self.schema(held.label)
        )
        self._lost += gone
        if gone:
            return None
        kept: list[Annotation] = []
        for held in objects:
            schema = self.schema(held.label)
            if (
                schema is None or schema == self.schemas[held.label]
            ):  # None: a text where the project has no class
                kept.append(held)
            else:
                values = self.values(held.label, held.attributes, of_track=None)
                kept.append(replace(held, label=schema.name, attributes=values))
        return kept

    def values(self, name: str, stored: str | None, *, of_track: bool | None) -> str | None:
        """The values that the class's attributes accept by now: all, or those of a track or of its frames."""
        schema = self.schema(name)
        if schema is None or schema.attributes == self.schemas[name].attributes:
            return stored
        defs = [d for d in schema.attributes if of_track is None or (d.scope == "track") is of_track]
        return dump_values(reconcile_values(defs, load_values(stored)))

    def keeps(self, pictures: Iterable[str]) -> None:
        """These pictures or frames were left as they are, as :meth:`fitted` gave None."""
        self._kept += pictures

    def tell(self, report: Report) -> None:
        """Name the pictures that were kept as they were, and why."""
        reasons = [
            f"{_objects(count)} of {name!r}, which was deleted or merged during the import"
            for name, count in self._lost.items()
        ]
        if self._late:
            reasons.append(f"{_objects(self._late)} of a task that was archived or deleted during the import")
        elif self._late == 0:
            reasons.append("their task was archived or deleted during the import")
        if self._kept:
            kept = "it was" if len(self._kept) == 1 else "they were"
            report.noted(named_together(self._kept), f"kept as {kept}: {'; '.join(reasons)}")


def _objects(count: int) -> str:
    return f"{count:,} object" if count == 1 else f"{count:,} objects"


def _is_active(repo: ProjectRepository) -> bool:
    task_id = repo.tasks.current().task_id
    return any(task.task_id == task_id for task in repo.tasks.all())
