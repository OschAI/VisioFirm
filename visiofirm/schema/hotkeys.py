"""A project's keys must not answer to two things: each class's key against the rest of its editor."""

from __future__ import annotations

from visiofirm.annotypes import listed_task
from visiofirm.core.keys import label
from visiofirm.domain import Media
from visiofirm.errors import ValidationFailed
from visiofirm.schema.document import ProjectSchemaDocument, TaskDoc
from visiofirm.shortcuts import taken_by


def _types(doc: ProjectSchemaDocument, task: TaskDoc, media: Media) -> list[str]:
    """The annotation types in hand with this task's classes: its own, or every one a video has."""
    return [other.type for other in doc.tasks if not other.archived] if media == "video" else [task.type]


def check_class_hotkeys(
    doc: ProjectSchemaDocument, media: Media, *, stored: ProjectSchemaDocument | None = None
) -> None:
    """Refuse a class key that another class of the task, an item field or an action of its editor has.

    A video has its events and segments in hand beside its shapes, and lists
    the classes of one task: only those take keys. ``stored`` is the project's
    document before the change: a conflict it already has (an action a release
    added later, say) must not block every other edit of it.
    """
    # A bare digit on a field is Alt with it, as the editors press it.
    fields = {key if "+" in key else f"alt+{key}": defn.key for defn in doc.fields if (key := defn.hotkey)}
    active = [task for task in doc.tasks if not task.archived]
    listed = active[listed_task([task.type for task in active])] if active and media == "video" else None
    before = {task.key: task for task in stored.tasks} if stored else {}
    for task in active:
        earlier = before.get(task.key)
        kept = {cls.name: cls.hotkey for cls in earlier.classes} if earlier else {}
        owners: dict[str, str] = {}
        for cls in task.classes:
            key = cls.hotkey
            if key is None:
                continue
            where = {"task": task.key, "class_name": cls.name, "key": key}
            if key in owners:
                raise ValidationFailed(f"{label(key)} already picks “{owners[key]}”", **where)
            owners[key] = cls.name
            if key in fields:
                raise ValidationFailed(f"{label(key)} already sets the field “{fields[key]}”", **where)
            same = kept.get(cls.name) == key
            if listed is not None and task is not listed and not same:
                raise ValidationFailed(
                    f"The video editor lists the classes of “{listed.name or listed.key}”: "
                    "only those have a key",
                    **where,
                )
            action = taken_by(key, media, _types(doc, task, media))
            had = same and stored and earlier and taken_by(key, media, _types(stored, earlier, media))
            if action is not None and not had:
                raise ValidationFailed(f"{label(key)} is the shortcut of “{action.label}” here", **where)
