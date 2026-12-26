"""Whether a ``project.json`` document can be a project's."""

from __future__ import annotations

from pydantic import ValidationError

from visiofirm.annotypes import AnnotationType, get_type
from visiofirm.core.fields import parse_field_schema
from visiofirm.db.scope import ProjectScope
from visiofirm.domain import Media
from visiofirm.errors import ValidationFailed
from visiofirm.schema.document import ProjectSchemaDocument, TaskDoc
from visiofirm.schema.hotkeys import check_class_hotkeys
from visiofirm.services.annotation_tasks import check_combination
from visiofirm.services.columns import check_source


def validate_document(
    doc: ProjectSchemaDocument,
    media: Media,
    *,
    scope: ProjectScope | None = None,
    stored: ProjectSchemaDocument | None = None,
) -> None:
    """Refuse a document that a project of this media cannot have. Of a project: its ``scope``, and what is
    ``stored`` before the change."""
    if doc.media is not None and doc.media != media:
        raise ValidationFailed("The document's media does not match the project", media=media)
    if not doc.tasks:
        raise ValidationFailed("A project keeps at least one task")
    keys = [task.key for task in doc.tasks]
    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    if duplicates:
        raise ValidationFailed("Task keys must be unique", keys=duplicates)
    check_combination(media, [_checked_task(task, media) for task in doc.tasks])
    parse_field_schema([f.model_dump(mode="json", exclude_none=True) for f in doc.fields], media=media)
    check_class_hotkeys(doc, media, stored=stored)
    _check_derived(doc)
    unknown_weights = sorted(set(doc.field_weights) - {defn.key for defn in doc.fields})
    if unknown_weights:
        raise ValidationFailed("field_weights names unknown fields", fields=unknown_weights)
    # A column stays as it is when what it shows is removed: only a new or changed one is checked.
    before = {column.key: column.source for column in stored.columns} if stored else {}
    for column in doc.columns:
        if column.source != before.get(column.key):
            check_source(column.source, doc, scope)


def _checked_task(task: TaskDoc, media: Media) -> AnnotationType:
    """Its type, once its options and classes suit it."""
    kind = get_type(task.type)
    try:
        kind.config.model_validate(task.config)
    except ValidationError as exc:
        raise ValidationFailed(
            "These options do not suit this annotation type", type=kind.key, config=task.config
        ) from exc
    if len({cls.name for cls in task.classes}) != len(task.classes):
        raise ValidationFailed("Class names must be unique within a task", task=task.key)
    for cls in task.classes:
        attributes = [defn.model_dump(mode="json", exclude_none=True) for defn in cls.attributes]
        parse_field_schema(attributes, media=media)
    return kind


def _check_derived(doc: ProjectSchemaDocument) -> None:
    """A count that is worked out needs a task of events to count."""
    types = {task.key: task.type for task in doc.tasks}
    for defn in doc.fields:
        if defn.derive is None:
            continue
        names = {"field": defn.key, "task": defn.derive.task}
        if defn.derive.task not in types:
            raise ValidationFailed("A derived count names an unknown event task", **names)
        if types[defn.derive.task] != "event":
            raise ValidationFailed("A derived count must name an event task", **names)
