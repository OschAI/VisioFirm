"""The classes of a task: their order, their attributes, and the changes that everything labelled follows."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.sql import ColumnElement

from visiofirm.core.fields import AttributeDef, ClassSchema, dump_attribute_schema, load_attribute_schema
from visiofirm.core.skeletons import Skeleton, dump_skeleton, load_skeleton
from visiofirm.db.class_edits import delete_labelled, fit_attributes, items_labelled, relabel
from visiofirm.db.class_guard import ClassAction, ClassEdit, ask
from visiofirm.db.engine import among, connection, count_rows, insert_ignore
from visiofirm.db.project_schema import record_change
from visiofirm.db.projects import ProjectDetails
from visiofirm.db.runs import rename_in_counts
from visiofirm.db.scope import AnyTable, ProjectScope
from visiofirm.db.tables import (
    annotation,
    project,
    project_class,
    project_task,
    set_annotation,
    timeline_item,
)
from visiofirm.db.tasks import Tasks, class_task
from visiofirm.domain import SetupType
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.schema.class_names import class_name

_IN_ORDER = (project_class.c.position, project_class.c.id)
_SCHEMA = (
    project_class.c.name,
    project_class.c.attributes,
    project_class.c.skeleton,
    project_class.c.hotkey,
)


class Classes:
    """The classes of the task the repository is bound to, else of the project's first.

    Each change waits for the one before it, then reads what that one stored, and is stored as a whole.
    """

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    def _of_task(self, table: AnyTable) -> ColumnElement[bool]:
        """The rows of ``table`` that are the class task's: a task is one project's alone."""
        return table.c.task_id == class_task(self._scope)

    # ------------------------------------------------------------------ read
    def names(self) -> list[str]:
        """In their declared order (YOLO import indexes into this)."""
        owned = self._of_task(project_class)
        with connection() as conn:
            found = conn.execute(select(project_class.c.name).where(owned).order_by(*_IN_ORDER))
            return list(found.scalars())

    def names_by_task(self) -> dict[int, list[str]]:
        """Every task's classes in their order, archived tasks' too, by task id, in one query."""
        statement = (
            select(project_class.c.task_id, project_class.c.name)
            .where(project_class.c.project_id == self._scope.project_id)
            .order_by(*_IN_ORDER)
        )
        grouped: dict[int, list[str]] = {}
        with connection() as conn:
            for task_id, name in conn.execute(statement):
                grouped.setdefault(task_id, []).append(name)
        return grouped

    def by_id(self) -> dict[int, ClassSchema]:
        """The classes in their order, by what stays the same when one is renamed."""
        chosen = select(project_class.c.id, *_SCHEMA).where(self._of_task(project_class)).order_by(*_IN_ORDER)
        with connection() as conn:
            return {row["id"]: _class_schema(row) for row in conn.execute(chosen).mappings()}

    def schemas(self) -> dict[str, ClassSchema]:
        """The classes with their attribute schemas and skeleton templates."""
        statement = select(*_SCHEMA).where(self._of_task(project_class)).order_by(*_IN_ORDER)
        with connection() as conn:
            return {row["name"]: _class_schema(row) for row in conn.execute(statement).mappings()}

    def schemas_by_task(self) -> dict[int, dict[str, ClassSchema]]:
        """Every task's class schemas, archived tasks' too, by task id."""
        statement = (
            select(project_class.c.task_id, *_SCHEMA)
            .where(project_class.c.project_id == self._scope.project_id)
            .order_by(*_IN_ORDER)
        )
        grouped: dict[int, dict[str, ClassSchema]] = {}
        with connection() as conn:
            for row in conn.execute(statement).mappings():
                grouped.setdefault(row["task_id"], {})[row["name"]] = _class_schema(row)
        return grouped

    def schema(self, name: str) -> ClassSchema:
        """One class's schema; NotFound when the task has no such class."""
        found = self.schemas().get(name)
        if found is None:
            raise NotFound("Class not found", class_name=name, classes=self.names())
        return found

    def usage(self, name: str) -> dict[str, int]:
        """How many annotations and predictions a class has: what deleting it removes."""
        drawn = (self._of_task(annotation), annotation.c.label == name)
        with connection() as conn:
            human = count_rows(conn, annotation, *drawn, annotation.c.confidence.is_(None))
            predicted = count_rows(conn, annotation, *drawn, annotation.c.confidence.is_not(None))
            # Objects in people's own sets and timeline labels count as
            # annotations: deleting the class removes them too.
            for table in (set_annotation, timeline_item):
                human += count_rows(conn, table, self._of_task(table), table.c.label == name)
        return {"annotations": human, "predictions": predicted}

    def _objects(self, names: Sequence[str]) -> int:
        """How many objects these classes have, suggestions included."""
        return sum(sum(self.usage(name).values()) for name in names)

    def holders(self, names: Sequence[str]) -> tuple[list[int], list[int]]:
        """The images whose final annotation uses one of these classes, and the annotation sets that do."""
        final = select(annotation.c.image_id).where(
            self._of_task(annotation), annotation.c.label.in_(names), annotation.c.confidence.is_(None)
        )
        in_sets = select(set_annotation.c.set_id).where(
            self._of_task(set_annotation), set_annotation.c.label.in_(names)
        )
        with connection() as conn:
            images = conn.execute(final.distinct()).scalars()
            return list(images), list(conn.execute(in_sets.distinct()).scalars())

    # ----------------------------------------------------------------- write
    def _ask(self, action: ClassAction, **payload: object) -> None:
        """Whether the class list may be changed so: every write below asks before it stores anything."""
        ask(self._scope, lambda: [ClassEdit(action, payload, Tasks(self._scope).stored().key)])

    def _ask_to_add(self, wanted: Sequence[str]) -> None:
        """The same for classes of which some may be there already."""

        def edits() -> list[ClassEdit]:
            there = set(self.names())
            new = [name for name in wanted if name not in there]
            return [ClassEdit("add", {"classes": new}, Tasks(self._scope).stored().key)] if new else []

        ask(self._scope, edits)

    def add(self, names: Iterable[str], *, record: bool = True) -> int:
        """New classes after the others; those there already stay as they are. How many were new."""
        return self._add([class_name(name) for name in names], record=record)

    def add_used(self, labels: Iterable[str]) -> None:
        """Classes for labels that objects have, called just as those: a save stores a label as it was sent.

        A blank label has no class.
        """
        self._add([label for label in labels if label.strip()], record=True)

    def _add(self, names: Iterable[str], *, record: bool) -> int:
        wanted = list(dict.fromkeys(names))
        if not wanted:
            return 0
        with self._scope.changing() as conn:
            self._ask_to_add(wanted)
            task_id = Tasks(self._scope).stored().task_id
            owned = project_class.c.task_id == task_id
            last = func.coalesce(func.max(project_class.c.position), -1)
            start = conn.execute(select(last + 1).where(owned)).scalar_one()
            before = count_rows(conn, project_class, owned)
            owner = {"project_id": self._scope.project_id, "task_id": task_id}
            conn.execute(
                insert_ignore(conn, project_class),
                [owner | {"name": name, "position": start + n} for n, name in enumerate(wanted)],
            )
            added = count_rows(conn, project_class, owned) - before
            if added and record:
                record_change(conn, self._scope, note=f"classes added: {', '.join(wanted)}")
        return added

    def set_schema(
        self,
        name: str,
        *,
        attributes: Sequence[AttributeDef],
        skeleton: Skeleton | None,
        hotkey: str | None = None,
    ) -> ClassSchema:
        """Replace a class's attribute schema, skeleton template and key."""
        with self._scope.changing() as conn:
            changed = conn.execute(
                update(project_class)
                .where(
                    project_class.c.project_id == self._scope.project_id,
                    self._of_task(project_class),
                    project_class.c.name == name,
                )
                .values(
                    attributes=dump_attribute_schema(attributes),
                    skeleton=dump_skeleton(skeleton),
                    hotkey=hotkey,
                )
            )
            if changed.rowcount == 0:
                raise NotFound("Class not found", class_name=name, classes=self.names())
            return self.schema(name)

    def reconcile(self, name: str, attributes: Sequence[AttributeDef]) -> int:
        """Drop the stored values that a class's new attributes do not accept; how many rows that changed."""
        with self._scope.changing() as conn:
            if name not in self.names():
                return 0
            return fit_attributes(conn, self._scope, Tasks(self._scope).stored(), name, attributes)

    def rename(self, old: str, new: str, *, dry_run: bool = False) -> int:
        """Rename a class and everything labelled with it; how many objects that were, or with ``dry_run`` are."""
        new = class_name(new)
        with self._scope.changing_objects() as conn:
            names = self.names()
            if old not in names:
                raise NotFound("Class not found", name=old)
            if new in names:
                raise ValidationFailed("That class already exists; merge instead", name=new)
            self._ask("rename", **{"from": old, "to": new})
            if dry_run:
                return self._objects([old])
            task = Tasks(self._scope).stored()
            images, videos = items_labelled(conn, task, [old])
            conn.execute(
                update(project_class)
                .where(project_class.c.task_id == task.task_id, project_class.c.name == old)
                .values(name=new)
            )
            changed = relabel(conn, self._scope, task, [old], new)
            self._scope.refresh_columns_of_many(conn, images, video_ids=videos)
            rename_in_counts(conn, self._scope, task.task_id, [old], new)
            ProjectDetails(self._scope).carry_class_styles({old: new})
            record_change(conn, self._scope, note=f"class renamed: {old} -> {new}")
        return changed

    def merge(self, sources: Sequence[str], target: str, *, dry_run: bool = False) -> int:
        """Fold ``sources`` into ``target`` (created if missing); how many objects were relabelled, or would be."""
        target = class_name(target)
        folded = [name for name in dict.fromkeys(sources) if name != target]
        with self._scope.changing_objects() as conn:
            names = self.names()
            missing = [name for name in folded if name not in names]
            if missing:
                raise NotFound("Class not found", names=missing)
            if not folded:
                return 0
            self._ask("merge", sources=folded, target=target)
            if dry_run:
                return self._objects(folded)
            self.add([target], record=False)
            task = Tasks(self._scope).stored()
            images, videos = items_labelled(conn, task, folded)
            moved = relabel(conn, self._scope, task, folded, target)
            conn.execute(
                delete(project_class).where(
                    project_class.c.task_id == task.task_id, project_class.c.name.in_(folded)
                )
            )
            self._scope.refresh_columns_of_many(conn, images, video_ids=videos)
            rename_in_counts(conn, self._scope, task.task_id, folded, target)
            ProjectDetails(self._scope).carry_class_styles(dict.fromkeys(folded))
            record_change(conn, self._scope, note=f"classes merged into {target}: {', '.join(folded)}")
        return moved

    def delete(self, name: str, *, delete_annotations: bool = False, dry_run: bool = False) -> int:
        """Remove a class; refuses while annotations use it unless told to delete them. How many that were, or are."""
        with self._scope.changing_objects() as conn:
            if name not in self.names():
                raise NotFound("Class not found", name=name)
            usage = self.usage(name)
            if any(usage.values()) and not delete_annotations:
                raise ValidationFailed("Class is still in use", name=name, **usage)
            self._ask("delete", name=name, delete_annotations=delete_annotations)
            if dry_run:
                return sum(usage.values())
            task = Tasks(self._scope).stored()
            images, videos = items_labelled(conn, task, [name])
            removed = delete_labelled(conn, self._scope, task, name)
            conn.execute(
                delete(project_class).where(
                    project_class.c.task_id == task.task_id, project_class.c.name == name
                )
            )
            self._scope.refresh_columns_of_many(conn, images, video_ids=videos)
            ProjectDetails(self._scope).carry_class_styles({name: None})
            record_change(conn, self._scope, note=f"class deleted: {name}")
        return removed

    def delete_objects(self, name: str) -> int:
        """Delete everything labelled with a class, and leave the class; how many objects that were."""
        with self._scope.changing_objects() as conn:
            return delete_labelled(conn, self._scope, Tasks(self._scope).stored(), name)

    def reorder(self, names: Sequence[str]) -> list[str]:
        """Put the classes in this order, which numbers them in a YOLO export."""
        with self._scope.changing() as conn:
            current = self.names()
            if len(names) != len(current) or set(names) != set(current):
                raise ValidationFailed("List every class exactly once", classes=current)
            if list(names) == current:
                return current
            self._ask("reorder", classes=list(names))
            for position, name in enumerate(names):
                conn.execute(
                    update(project_class)
                    .where(self._of_task(project_class), project_class.c.name == name)
                    .values(position=position)
                )
            record_change(conn, self._scope, note="classes reordered")
            return self.names()


def _class_schema(row: RowMapping) -> ClassSchema:
    return ClassSchema(
        name=row["name"],
        attributes=tuple(load_attribute_schema(row["attributes"])),
        skeleton=load_skeleton(row["skeleton"]),
        hotkey=row["hotkey"],
    )


@dataclass(frozen=True, slots=True)
class KeyedClass:
    """A class that a key picks, with the tasks beside its own."""

    folder: str
    setup_type: SetupType
    task_id: int
    name: str
    hotkey: str
    tasks: list[tuple[int, str]]  # the id and annotation type of each of the project's, in their order


def with_keys(folders: Collection[str], keys: Collection[str]) -> list[KeyedClass]:
    """The classes of these projects that one of these keys picks."""
    keyed = (
        select(
            project.c.folder,
            project.c.setup_type,
            project.c.id,
            project_task.c.id,
            project_class.c.name,
            project_class.c.hotkey,
        )
        .join(project_task, project_task.c.project_id == project.c.id)
        .join(project_class, project_class.c.task_id == project_task.c.id)
        .where(
            among(project.c.folder, folders),
            project_task.c.archived_at.is_(None),
            project_class.c.hotkey.in_(list(keys)),
        )
        .order_by(project.c.folder, project_class.c.position)
    )
    tasks: dict[int, list[tuple[int, str]]] = {}
    with connection() as conn:
        rows = conn.execute(keyed).all()
        theirs = among(project_task.c.project_id, {row[2] for row in rows})
        for project_id, task_id, type_key in conn.execute(
            select(project_task.c.project_id, project_task.c.id, project_task.c.type_key)
            .where(theirs, project_task.c.archived_at.is_(None))
            .order_by(project_task.c.position, project_task.c.id)
        ):
            tasks.setdefault(project_id, []).append((task_id, type_key))
    return [
        KeyedClass(folder, SetupType(setup_type), task_id, name, hotkey, tasks[project_id])
        for folder, setup_type, project_id, task_id, name, hotkey in rows
    ]
