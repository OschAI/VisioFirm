"""Asking whether the classes of a project may be changed, where they are changed.

Every write to a class list asks here, whatever led to it: a route, a tool, a saved schema, an undo, a
merge. What decides is above the database (:mod:`visiofirm.services.class_policy`), and is put in
:data:`deciders` when it is imported.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from visiofirm.db.scope import ProjectScope

# The first six can be asked for, one by one; the others change a task with the classes in it.
ClassAction = Literal[
    "add", "rename", "merge", "delete", "reorder", "recolour", "add_task", "archive_task", "delete_task"
]


@dataclass(frozen=True, slots=True)
class ClassEdit:
    """One change of a class list, with what the API takes for it."""

    action: ClassAction
    payload: dict[str, object] = field(default_factory=dict)
    task: str | None = None
    """The key of the task whose classes these are; a colour is the same in every task."""


# Given lazily: without a rule there is nothing to work out.
Edits = Callable[[], Sequence[ClassEdit]]
deciders: list[Callable[[ProjectScope, Edits], None]] = []


def ask(scope: ProjectScope, edits: Edits) -> None:
    """Refuse these changes if a rule does: an error is raised before anything of them is stored."""
    for decide in deciders:
        decide(scope, edits)
