"""How a person's name is shown. Whoever gave none has their username as the first, and no last."""

from __future__ import annotations


def full_name(first: str, last: str) -> str:
    return f"{first} {last}".strip()


def initials(first: str, last: str) -> str | None:
    """``A.L`` for Ada Lovelace, ``AD`` for somebody who is only called ada."""
    if first and last:
        return f"{first[0]}.{last[0]}"
    return (first or last)[:2].upper() or None
