"""What a change of the document would do to the work already done."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from visiofirm.core.fields import AttributeDef
from visiofirm.db.engine import connection
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.schema_values import StoredValues, Values
from visiofirm.schema.document import ProjectSchemaDocument, TaskDoc
from visiofirm.schemas.labels import SchemaImpact


def compute_impact(
    repo: ProjectRepository, current: ProjectSchemaDocument, proposed: ProjectSchemaDocument
) -> list[SchemaImpact]:
    """The destructive differences between two documents, with how much data each touches."""
    with connection() as conn:
        stored = StoredValues(conn, repo.project_id)
        impacts = [_of_field(loss) for loss in _losses(current.fields, proposed.fields, stored.answers())]
        task_ids = stored.task_ids()
        kept = {task.key: task for task in proposed.tasks}
        for task in current.tasks:
            impacts += _of_task(stored, task, kept.get(task.key), task_ids[task.key])
    return impacts


# --------------------------------------------------------------- fields alone
@dataclass(frozen=True, slots=True)
class _Loss:
    """A field or attribute that goes, gets another type, or loses an option; and how many values that touches."""

    before: AttributeDef
    after: AttributeDef | None
    option: str | None
    affected: int


def _losses(
    before: Sequence[AttributeDef], after: Sequence[AttributeDef], stored: Sequence[Values]
) -> Iterator[_Loss]:
    kept = {defn.key: defn for defn in after}
    for defn in before:
        now = kept.get(defn.key)
        given = [value for values in stored if (value := values.get(defn.key)) is not None]
        if now is None or now.type != defn.type:
            yield _Loss(defn, now, None, len(given))
        elif defn.type in ("select", "choice"):
            for option in _gone(defn, now):
                yield _Loss(defn, now, option, given.count(option))
        elif defn.type == "multi":
            for option in _gone(defn, now):
                chosen = sum(isinstance(value, list) and option in value for value in given)
                yield _Loss(defn, now, option, chosen)


def _gone(before: AttributeDef, after: AttributeDef) -> list[str]:
    return [option for option in before.options if option not in after.options]


# ------------------------------------------------------------- how it is said
def _of_field(loss: _Loss) -> SchemaImpact:
    key, affected = loss.before.key, loss.affected
    if loss.option is not None:
        return SchemaImpact(
            kind="option_removed",
            name=loss.option,
            field=key,
            option=loss.option,
            affected=affected,
            message=f"Option '{loss.option}' is removed from item field '{key}'; {affected} response(s) use it.",
        )
    if loss.after is None:
        return SchemaImpact(
            kind="field_removed",
            name=key,
            field=key,
            affected=affected,
            message=f"Item field '{key}' is removed; {affected} response(s) carry a value for it.",
        )
    return SchemaImpact(
        kind="field_retyped",
        name=key,
        field=key,
        affected=affected,
        message=f"Item field '{key}' changes type from {loss.before.type} to {loss.after.type}; "
        f"{affected} response(s) carry a value.",
    )


def _of_attribute(loss: _Loss, task: str, cls: str) -> SchemaImpact:
    key, affected = loss.before.key, loss.affected
    if loss.option is not None:
        return SchemaImpact(
            kind="attribute_option_removed",
            name=loss.option,
            task=task,
            field=key,
            option=loss.option,
            affected=affected,
            message=f"Option '{loss.option}' is removed from attribute '{key}' of class '{cls}' in task "
            f"'{task}'; {affected} item(s) use it.",
        )
    if loss.after is None:
        return SchemaImpact(
            kind="attribute_removed",
            name=key,
            task=task,
            field=key,
            affected=affected,
            message=f"Attribute '{key}' is removed from class '{cls}' in task '{task}'; "
            f"{affected} item(s) carry a value.",
        )
    return SchemaImpact(
        kind="attribute_retyped",
        name=key,
        task=task,
        field=key,
        affected=affected,
        message=f"Attribute '{key}' of class '{cls}' in task '{task}' changes type from "
        f"{loss.before.type} to {loss.after.type}; {affected} item(s) carry a value.",
    )


def _of_task(
    stored: StoredValues, before: TaskDoc, after: TaskDoc | None, task_id: int
) -> list[SchemaImpact]:
    key = before.key
    if after is None:
        affected = stored.labelled(task_id)
        gone = f"Task '{key}' is removed; {affected} annotation(s)/label(s) belong to it."
        return [SchemaImpact(kind="task_removed", name=key, task=key, affected=affected, message=gone)]
    if before.type != after.type:
        affected = stored.labelled(task_id)
        other = (
            f"Task '{key}' changes type from {before.type} to {after.type}; "
            f"{affected} annotation(s)/label(s) belong to it."
        )
        return [SchemaImpact(kind="task_retyped", name=key, task=key, affected=affected, message=other)]
    return [
        *_of_classes_gone(stored, before, after, task_id),
        *_of_classes_kept(stored, before, after, task_id),
    ]


def _of_classes_gone(
    stored: StoredValues, before: TaskDoc, after: TaskDoc, task_id: int
) -> Iterator[SchemaImpact]:
    for name in sorted({cls.name for cls in before.classes} - {cls.name for cls in after.classes}):
        affected = stored.labelled(task_id, name)
        message = f"Class '{name}' is removed from task '{before.key}'; {affected} item(s) carry it."
        yield SchemaImpact(
            kind="class_removed", name=name, task=before.key, affected=affected, message=message
        )


def _of_classes_kept(
    stored: StoredValues, before: TaskDoc, after: TaskDoc, task_id: int
) -> Iterator[SchemaImpact]:
    kept = {cls.name: cls for cls in after.classes}
    for cls in before.classes:
        if cls.name in kept and cls.attributes:
            values = stored.of_class(task_id, cls.name)
            for loss in _losses(cls.attributes, kept[cls.name].attributes, values):
                yield _of_attribute(loss, before.key, cls.name)
