"""How a class is called: as it is stored, wherever the name comes from."""

from __future__ import annotations

from collections.abc import Collection

from visiofirm.core.filenames import is_lost_in_an_address
from visiofirm.errors import UnfitName, ValidationFailed
from visiofirm.schema.document import ProjectSchemaDocument

LONGEST = 255  # characters, as the database keeps no longer one
_ONLY_DOTS = "A class's name cannot be only dots: an address with it leads elsewhere"


def fault_of(name: str) -> str | None:
    """Why no new class can have this name; a stored one may, from a version that took it."""
    if is_lost_in_an_address(name):
        return _ONLY_DOTS
    if len(name) > LONGEST:
        return f"A class's name has {LONGEST} characters at most. This one has {len(name)}: '{name[:40]}…'"
    return None


def class_name(name: str) -> str:
    """A new class's name as it is stored, without spaces around it."""
    cleaned = name.strip()
    if not cleaned:
        raise ValidationFailed("A class needs a name")
    if fault := fault_of(cleaned):
        raise UnfitName(fault, name=cleaned[:LONGEST])
    return cleaned


def named(sent: str, names: Collection[str]) -> str:
    """The class an object is sent with: one stored under just that name, else without spaces around it.

    A blank one is refused where the object is checked: an image may have had it since 1.6.
    """
    return sent if sent in names else sent.strip()


def with_clean_names(sent: ProjectSchemaDocument, stored: ProjectSchemaDocument) -> ProjectSchemaDocument:
    """The document with its class names as they are stored everywhere else, refused if one is blank.

    A name that a task has already stays: another would remove that class with all it labels.
    """
    there = {(task.key, cls.name) for task in stored.tasks for cls in task.classes}
    tasks = [
        task.model_copy(
            update={
                "classes": [
                    cls
                    if (task.key, cls.name) in there
                    else cls.model_copy(update={"name": class_name(cls.name)})
                    for cls in task.classes
                ]
            }
        )
        for task in sent.tasks
    ]
    return sent.model_copy(update={"tasks": tasks})
