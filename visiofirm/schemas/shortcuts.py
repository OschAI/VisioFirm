"""Wire contracts for the editors' keys."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from visiofirm.schemas.base import Schema


class ShortcutAction(Schema):
    """One action of the editors, and the keys that run it for you."""

    id: str
    label: str
    group: str
    editors: list[Literal["image", "video"]]
    types: list[str] = Field(description="The annotation types whose tasks have it; empty for all.")
    not_types: list[str] = Field(description="The annotation types that do not.")
    keys: list[str] = Field(description="What runs it for you, e.g. ['ctrl+shift+z']; empty for no key.")
    default_keys: list[str]
    edits: bool = Field(description="It changes annotations, so it is off on a read-only image.")
    needs: str = Field(description="What has to be there first, when it cannot run.")
    help: str = Field(description="Actions with the same text share a row of the shortcuts card.")
    gesture: str = Field(description="A mouse gesture or a family of keys, which cannot be changed.")


class ShortcutWarning(Schema):
    """One of your keys that a class of a project also has: there, the class wins."""

    action: str
    key: str
    project: str
    class_name: str
    message: str


class Shortcuts(Schema):
    groups: list[str] = Field(description="The order the groups are shown in.")
    actions: list[ShortcutAction]
    custom: dict[str, list[str]] = Field(description="Only the actions you gave other keys.")
    warnings: list[ShortcutWarning] = Field(default_factory=list)


class ShortcutsReplace(Schema):
    shortcuts: dict[str, list[str]] = Field(
        description="Every key of your own, by action id; an action left out has its default. {} resets them all."
    )


class ShortcutsPatch(Schema):
    shortcuts: dict[str, list[str] | None] = Field(
        description="The actions to change, by id: their keys, [] for none, or null for the default."
    )
