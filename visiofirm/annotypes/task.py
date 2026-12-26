"""A project's annotation task: what it is called, and the type it is of."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from visiofirm.annotypes.base import AnnotationType


@dataclass(frozen=True, slots=True)
class ProjectTask:
    """One annotation task of a project: its own type, classes and exports.

    A preset ("Bounding Box", "Segmentation"...) is a project with one task;
    a multi-task project has several, each answered on the same items.
    ``config`` holds the type's per-task options, validated by the type.
    """

    task_id: int
    key: str
    name: str
    type_key: str
    type_version: int = 1
    config: str = "{}"
    position: int = 0
    archived: bool = False

    @property
    def type(self) -> AnnotationType:
        from visiofirm.annotypes import get_type

        return get_type(self.type_key)
