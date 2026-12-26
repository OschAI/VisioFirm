"""One entry of the editors' shortcut list, :data:`visiofirm.shortcuts.ACTIONS`."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

Editor = Literal["image", "video"]
IMAGE: tuple[Editor, ...] = ("image",)
VIDEO: tuple[Editor, ...] = ("video",)
BOTH: tuple[Editor, ...] = ("image", "video")

#: The headings of the shortcuts card, in their order.
GROUPS = (
    "General",
    "Navigate",
    "Tools",
    "Edit",
    "Suggestions",
    "Keypoints",
    "Text",
    "3D",
    "Timeline",
    "View",
)


@dataclass(frozen=True)
class Action:
    """One thing an editor does. ``types`` limits it to tasks of those annotation types."""

    id: str
    label: str
    group: str
    editors: tuple[Editor, ...]
    keys: tuple[str, ...] = ()
    types: tuple[str, ...] = ()
    not_types: tuple[str, ...] = ()
    #: It changes annotations, so a read-only pass or archived project has no use for it.
    edits: bool = False
    #: What has to be there first, said where the action is offered but cannot run.
    needs: str = ""
    #: Rows of the shortcuts card with the same text are one row.
    help: str = ""
    #: A mouse gesture or a family of keys: listed in the card, never run or remapped from here.
    gesture: str = ""

    def applies(self, editor: Editor, types: Iterable[str]) -> bool:
        """Whether a task of one of these types has it."""
        if editor not in self.editors:
            return False
        found = set(types)
        return (not self.types or bool(found & set(self.types))) and not (
            self.not_types and found <= set(self.not_types)
        )
