"""Terminal output and prompts.

Small on purpose: a table, a few prompt shapes and colour that disables itself
when the output is not a terminal. Pulling in a console library for this would
add a megabyte to an install whose whole point is to be light.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable, Sequence
from typing import TextIO

from visiofirm.core.addresses import shown_in

_CODES = {"dim": "2", "bold": "1", "red": "31", "green": "32", "yellow": "33", "cyan": "36"}


def paint(text: str, style: str, to: TextIO | None = None) -> str:
    """The text in a style, if where it is printed (standard output, or ``to``) is a terminal."""
    if style not in _CODES or os.environ.get("NO_COLOR") or not (to or sys.stdout).isatty():
        return text
    return f"\033[{_CODES[style]}m{text}\033[0m"


def heading(text: str) -> None:
    print(f"\n{paint(text, 'bold')}")


def info(text: str) -> None:
    print(text)


def hint(text: str) -> None:
    print(paint(text, "dim"))


def detail(text: str) -> None:
    """More about an error, or progress: beside the answer, so a script reading that is not given it."""
    print(paint(shown_in(text), "dim", sys.stderr), file=sys.stderr)


def success(text: str) -> None:
    print(f"{paint('✓', 'green')} {text}")


def warn(text: str) -> None:
    print(f"{paint('!', 'yellow', sys.stderr)} {shown_in(text)}", file=sys.stderr)


def error(text: str) -> None:
    print(f"{paint('✗', 'red', sys.stderr)} {shown_in(text)}", file=sys.stderr)


def table(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> None:
    """Print a left-aligned table, or a dash when there is nothing to show."""
    body = [[("" if cell is None else str(cell)) for cell in row] for row in rows]
    if not body:
        hint("  (none)")
        return
    widths = [max(len(str(headers[i])), *(len(row[i]) for row in body)) for i in range(len(headers))]
    print("  " + "  ".join(paint(str(h).ljust(widths[i]), "dim") for i, h in enumerate(headers)))
    for row in body:
        print("  " + "  ".join(row[i].ljust(widths[i]) for i in range(len(headers))).rstrip())


def interactive() -> bool:
    """Whether prompting the user makes sense in this process."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{paint(default, 'cyan')}]" if default else ""
    answer = input(f"{prompt}{suffix}: ").strip()
    return answer or default


def ask_int(prompt: str, default: int, *, minimum: int = 0, maximum: int = 65535) -> int:
    while True:
        raw = ask(prompt, str(default))
        try:
            value = int(raw)
        except ValueError:
            error(f"'{raw}' is not a number.")
            continue
        if minimum <= value <= maximum:
            return value
        error(f"Enter a number between {minimum} and {maximum}.")


def confirm(prompt: str, *, default: bool = True) -> bool:
    options = "Y/n" if default else "y/N"
    while True:
        answer = input(f"{prompt} [{options}]: ").strip().lower()
        if not answer:
            return default
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        error("Answer y or n.")


def choose(prompt: str, options: Sequence[tuple[str, str]], default: int = 0) -> str:
    """Pick one of ``(value, description)``; returns the chosen value."""
    print(f"\n{prompt}")
    for index, (value, description) in enumerate(options, start=1):
        marker = paint("›", "cyan") if index - 1 == default else " "
        print(f"  {marker} {index}. {value}{paint(' — ' + description, 'dim') if description else ''}")
    while True:
        raw = input(f"Choice [{default + 1}]: ").strip()
        if not raw:
            return options[default][0]
        if raw.isdecimal() and 1 <= int(raw) <= len(options):
            return options[int(raw) - 1][0]
        error(f"Enter a number between 1 and {len(options)}.")


def secret(prompt: str) -> str:
    from getpass import getpass

    return getpass(f"{prompt}: ")
