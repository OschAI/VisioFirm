"""Key combinations, in one spelling: ``ctrl+shift+z``, the modifiers in that order, then one key.

``ctrl`` is Ctrl, or Cmd on a Mac. Letters and symbols are the character
typed, so they follow the keyboard's layout; digits are the physical key,
because AZERTY and others type them with Shift, and so are the letters of
another alphabet. ``static/ts/core/keys.ts`` reads a key press into the same spelling.
"""

from __future__ import annotations

import re

from visiofirm.errors import ValidationFailed

_MODIFIERS = (
    dict.fromkeys(("ctrl", "control", "cmd", "command", "meta", "mod"), "ctrl")
    | dict.fromkeys(("alt", "option"), "alt")
    | {"shift": "shift"}
)
_ALIASES = {
    " ": "space",
    "escape": "esc",
    "del": "delete",
    "return": "enter",
    "+": "plus",
    "arrowleft": "left",
    "arrowright": "right",
    "arrowup": "up",
    "arrowdown": "down",
}
_NAMED = frozenset(
    "space esc delete backspace enter tab left right up down home end pageup pagedown insert plus".split()
) | {f"f{n}" for n in range(1, 13)}
_CLASS_KEY = re.compile(r"(shift\+)?[a-z1-9]")


def normalize(combo: str) -> str:
    """A key combination in its one spelling, or :class:`ValidationFailed`."""
    text = combo.strip().lower() if combo != " " else "space"
    # The plus key itself: "ctrl++" and "+".
    if text.endswith("+"):
        text = f"{text[:-1]}plus"
    *modifiers, key = [part.strip() for part in text.split("+")]
    key = _ALIASES.get(key, key)
    if any(part not in _MODIFIERS for part in modifiers) or not (key in _NAMED or _is_character(key)):
        raise ValidationFailed("Not a key combination", keys=combo)
    held = {_MODIFIERS[part] for part in modifiers}
    # A symbol is the character typed: Shift, where it takes Shift, is already in it.
    if key == "plus" or (len(key) == 1 and not key.isalnum()):
        held.discard("shift")
    return "+".join([*(name for name in ("ctrl", "alt", "shift") if name in held), key])


def _is_character(key: str) -> bool:
    return len(key) == 1 and key.isprintable() and not key.isspace()


def label(combo: str) -> str:
    """A combination as a person writes it: ``Ctrl+Shift+Z``."""
    return "+".join("+" if part == "plus" else part.capitalize() for part in combo.split("+"))


def normalize_class_key(combo: str) -> str:
    """A class's own key: a letter or a digit, alone or with Shift."""
    key = normalize(combo)
    if not _CLASS_KEY.fullmatch(key):
        raise ValidationFailed(
            "A class key is a letter or a digit from 1 to 9, alone or with Shift", key=combo
        )
    return key
