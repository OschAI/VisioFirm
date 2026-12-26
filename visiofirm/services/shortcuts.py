"""A person's own keys for the editors' actions: which they may choose, and what each action answers to then."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import cache

from visiofirm.annotypes import all_types, listed_task
from visiofirm.core.keys import label, normalize
from visiofirm.db import classes
from visiofirm.db.organisations import get_organisation_store
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.shortcuts import ShortcutAction, Shortcuts, ShortcutWarning
from visiofirm.shortcut_action import GROUPS, Action, Editor
from visiofirm.shortcuts import ACTIONS, BY_ID

MAX_KEYS = 3

# --------------------------------------------------------------- kept keys
# Combinations the browser or the system keeps: a page either never sees them or would break them.
_BROWSER = frozenset(
    "ctrl+w ctrl+t ctrl+n ctrl+q ctrl+r ctrl+l ctrl+p ctrl+f ctrl+j ctrl+h ctrl+u ctrl+tab ctrl+plus ctrl+- ctrl+= "
    "ctrl+shift+w ctrl+shift+t ctrl+shift+n ctrl+shift+r ctrl+shift+i ctrl+shift+j ctrl+shift+c ctrl+shift+tab "
    "ctrl+shift+delete alt+f4 alt+left alt+right alt+home alt+d alt+e alt+f alt+tab f1 f3 f5 f6 f7 f10 f11 f12".split()
)
# Keys whose meaning depends on what is in hand: they close, confirm and move the focus.
_KEPT = frozenset({"esc", "enter", "tab"})


# ----------------------------------------------------------------- conflicts
def _together(a: Action, b: Action) -> bool:
    """Whether one editor can have both at once. A video's tasks are all in hand at once."""
    if "video" in a.editors and "video" in b.editors:
        return True
    if not set(a.editors) & set(b.editors):
        return False
    return any(a.applies("image", [kind.key]) and b.applies("image", [kind.key]) for kind in all_types())


@cache
def shared_defaults() -> frozenset[frozenset[str]]:
    """The pairs that share a key as shipped: the first in the list wins while it applies."""
    found = set()
    for index, a in enumerate(ACTIONS):
        for b in ACTIONS[index + 1 :]:
            if set(a.keys) & set(b.keys) and _together(a, b):
                found.add(frozenset((a.id, b.id)))
    return frozenset(found)


def _conflicts(action: Action, key: str, keys: Mapping[str, Sequence[str]]) -> list[Action]:
    """The other actions already on this key wherever ``action`` is offered."""
    return [
        other
        for other in ACTIONS
        if other.id != action.id
        and key in keys[other.id]
        and frozenset((action.id, other.id)) not in shared_defaults()
        and _together(action, other)
    ]


def check(overrides: Mapping[str, Sequence[str]], known: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    """A person's own keys, in one spelling and without those equal to the default.

    Refused: an unknown or fixed action, a key the browser keeps, a digit
    (they pick classes, fields and tasks) and a key another action has.
    ``known`` are the keys already stored: an action a release adds later with
    one of them must not block every other change (:func:`resolve` takes it away).
    """
    own: dict[str, list[str]] = {}
    for action_id, combos in overrides.items():
        action = BY_ID.get(action_id)
        if action is None:
            raise ValidationFailed("No such action", action=action_id)
        if action.gesture:
            raise ValidationFailed(f"“{action.label}” has no key to change", action=action_id)
        if len(combos) > MAX_KEYS:
            raise ValidationFailed(f"An action takes at most {MAX_KEYS} shortcuts", action=action_id)
        keys = list(dict.fromkeys(normalize(combo) for combo in combos))
        for key in keys:
            _refuse_reserved(action, key)
        if keys != list(action.keys):
            own[action_id] = keys
    effective = {action.id: own.get(action.id, action.keys) for action in ACTIONS}
    for action in ACTIONS:
        if own.get(action.id) == known.get(action.id):
            continue
        for key in effective[action.id]:
            found = _conflicts(action, key, effective)
            if found:
                names = " and ".join(f"“{other.label}”" for other in found)
                raise ValidationFailed(
                    f"{label(key)} is already {names}",
                    action=action.id,
                    key=key,
                    conflicts=[other.id for other in found],
                )
    return own


def _refuse_reserved(action: Action, key: str) -> None:
    bare = key.rsplit("+", 1)[-1]
    if key in _BROWSER and key not in action.keys:
        raise ValidationFailed(f"{label(key)} belongs to the browser", action=action.id, key=key)
    if bare in _KEPT:
        raise ValidationFailed(
            f"{label(bare)} closes, confirms or moves the focus, so it cannot be changed",
            action=action.id,
            key=key,
        )
    if bare.isdigit():
        raise ValidationFailed(
            "Digits pick classes, fields and tasks, so a tool cannot use them", action=action.id, key=key
        )


def stored(overrides: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    """Keys read back from the database: an action a later release dropped is ignored."""
    return {
        action_id: list(keys)
        for action_id, keys in overrides.items()
        if action_id in BY_ID and not BY_ID[action_id].gesture
    }


def resolve(overrides: Mapping[str, Sequence[str]]) -> list[ShortcutAction]:
    """Every action with the keys it answers to. A key someone chose is taken from any default that has it:
    a release that gives a new action the same one does not break theirs."""
    out: list[ShortcutAction] = []
    for action in ACTIONS:
        keys = list(overrides.get(action.id, action.keys))
        if action.id not in overrides:
            keys = [
                key
                for key in keys
                if not any(
                    key in taken
                    and frozenset((action.id, other)) not in shared_defaults()
                    and _together(action, BY_ID[other])
                    for other, taken in overrides.items()
                )
            ]
        out.append(
            ShortcutAction(
                id=action.id,
                label=action.label,
                group=action.group,
                editors=list(action.editors),
                types=list(action.types),
                not_types=list(action.not_types),
                keys=keys,
                default_keys=list(action.keys),
                edits=action.edits,
                needs=action.needs,
                help=action.help,
                gesture=action.gesture,
            )
        )
    return out


# ------------------------------------------------------------- what is shown
def view(user_id: int, overrides: Mapping[str, Sequence[str]]) -> Shortcuts:
    """What ``GET /me/shortcuts`` answers: the actions, the person's own keys and where a class hides one."""
    return Shortcuts(
        groups=list(GROUPS),
        actions=resolve(overrides),
        custom={key: list(value) for key, value in overrides.items()},
        warnings=_class_warnings(user_id, overrides),
    )


def _class_warnings(user_id: int, overrides: Mapping[str, Sequence[str]]) -> list[ShortcutWarning]:
    """Classes of the person's projects that use one of their own keys: the class wins in that project."""
    chosen = {key: BY_ID[action_id] for action_id, keys in overrides.items() for key in keys}
    if not chosen:
        return []
    folders = [record.name for record in get_organisation_store().projects_visible_to(user_id)]
    found = []
    for keyed in classes.with_keys(folders, chosen):
        action, key = chosen[keyed.hotkey], keyed.hotkey
        editor: Editor = "video" if keyed.setup_type.media == "video" else "image"
        types = [kind for task_id, kind in keyed.tasks if editor == "video" or task_id == keyed.task_id]
        if editor == "video" and keyed.tasks[listed_task(types)][0] != keyed.task_id:
            continue
        if action.applies(editor, types):
            found.append(
                ShortcutWarning(
                    action=action.id,
                    key=key,
                    project=keyed.folder,
                    class_name=keyed.name,
                    message=f"{label(key)} picks “{keyed.name}” in {keyed.folder}, so “{action.label}” "
                    "has no key while its classes are in hand",
                )
            )
    return found
