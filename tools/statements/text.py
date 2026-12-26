"""The record as text: a heading per step, a statement a line."""

from __future__ import annotations

HEAD = """\
Written by `python -m tools.statements`, and compared by tests/test_statements.py: what each step of a
walk through VisioFirm asks the database, in order. `?` and `(…)` stand for values and `table.*` for every
column of a table. A block from `transaction` to `commit` is stored together, `LOCK` holds rows until its
end, and a statement on a second connection meanwhile says so.
"""


def text(steps: list[tuple[str, list[str]]]) -> str:
    said = [HEAD]
    said += [f"## {name}\n" + "".join(f"{line}\n" for line in lines) for name, lines in _shortened(steps)]
    return "\n".join(said)


SIGN_IN, OPEN = "Ask who I am", "See a project's classes"


def _shortened(steps: list[tuple[str, list[str]]]) -> list[tuple[str, list[str]]]:
    """Each request signs in and most open a project: written out once, and named from then on."""
    found = dict(steps)
    signed, opened = found[SIGN_IN], found[OPEN][:-1]
    named = [(opened, f'(as in "{OPEN}", up to its last line)'), (signed, f'(as in "{SIGN_IN}")')]
    return [
        (name, _folded(lines if name in (SIGN_IN, OPEN) else _named(lines, named))) for name, lines in steps
    ]


def _named(lines: list[str], parts: list[tuple[list[str], str]]) -> list[str]:
    out: list[str] = []
    place = 0
    while place < len(lines):
        for part, name in parts:
            if part and lines[place : place + len(part)] == part:
                out.append(name)
                place += len(part)
                break
        else:
            out.append(lines[place])
            place += 1
    return out


def _folded(lines: list[str]) -> list[str]:
    """What a loop asks once per turn, written once with a count: one line first, then several."""
    for longest in (1, 40):
        out: list[str] = []
        while lines:
            size, times = _repeated(lines, longest)
            out += lines[:size]
            if times > 1:
                out[-1] += f"  [{times} times]" if size == 1 else f"  [these {size} lines {times} times]"
            lines = lines[size * times :]
        lines = out
    return lines


def _repeated(lines: list[str], longest: int) -> tuple[int, int]:
    """How many of the first lines come again right after, and how often in all."""
    for size in range(1, min(longest, len(lines) // 2) + 1):
        times = 1
        while lines[size * times : size * (times + 1)] == lines[:size]:
            times += 1
        if times > 1:
            return size, times
    return 1, 1
