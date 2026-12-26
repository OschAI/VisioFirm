"""What one document changes of the class lists of another."""

from __future__ import annotations

from visiofirm.db.class_guard import ClassEdit
from visiofirm.schema.document import ProjectSchemaDocument, TaskDoc


def class_edits(current: ProjectSchemaDocument, proposed: ProjectSchemaDocument) -> list[ClassEdit]:
    """The classes and tasks with classes that storing ``proposed`` adds, removes or puts in another order."""
    before = {task.key: task for task in current.tasks}
    kept = {task.key for task in proposed.tasks}
    edits = [ClassEdit("delete_task", task=key) for key, t in before.items() if key not in kept and t.classes]
    for task in proposed.tasks:
        if task.key in before:
            edits += _of_task(before[task.key], task)
        elif task.classes:
            edits.append(ClassEdit("add_task", task=task.key))
    return edits


def _of_task(before: TaskDoc, after: TaskDoc) -> list[ClassEdit]:
    old, new = [cls.name for cls in before.classes], [cls.name for cls in after.classes]
    edits = [
        ClassEdit("delete", {"name": name, "delete_annotations": False}, after.key)
        for name in old
        if name not in new
    ]
    if added := [name for name in new if name not in old]:
        edits.append(ClassEdit("add", {"classes": added}, after.key))
    # With others added or removed, the order asked for is one that nobody could approve on its own.
    elif not edits and new != old:
        edits.append(ClassEdit("reorder", {"classes": new}, after.key))
    return edits
