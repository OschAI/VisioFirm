"""A browser's stack trace, with the places in the bundled front end led back to its sources.

An error is reported at a place in a file of ``static/dist``, which means
nothing to a reader. The source map beside that file (https://tc39.es/ecma426/)
gives the module and the line in ``static/ts``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from functools import lru_cache

from visiofirm import assets

_PLACE = re.compile(r"/static/dist/(?P<file>[\w-]+\.js):(?P<line>\d+):(?P<column>\d+)")
_FRAME = re.compile(
    r"(?:at\s+(?:(?P<fn>[^\s(]+)\s+\()?|(?P<ffn>[^@\s]*)@)(?P<url>[a-z]+://[^\s)]+?|/[^\s)]+?):\d+:\d+\)?"
)
_ORIGIN = re.compile(r"[a-z]+://[^/\s]+")
# What a build adds to a name: a hash to a file's, a number to one of two functions called the same.
_BUILT = re.compile(r"-[A-Z0-9]{8}(?=\.js$)|\d+$")
# As many frames as a browser gives by default; each may read a map.
_FRAMES = 10
_DIGITS = {c: i for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/")}


def _numbers(segment: str) -> list[int]:
    """The signed numbers of a segment, each in groups of five bits, the lowest first, its sign in the last bit."""
    numbers, value, shift = [], 0, 0
    for character in segment:
        digit = _DIGITS[character]
        value |= (digit & 31) << shift
        shift += 5
        if not digit & 32:
            numbers.append(-(value >> 1) if value & 1 else value >> 1)
            value = shift = 0
    return numbers


def _segments(mappings: str, wanted: int) -> Iterator[tuple[int, int, int, int]]:
    """Of the bundled line ``wanted``: each column where a piece starts, with its source, line and column there."""
    source = line = column = 0
    for number, pieces in enumerate(mappings.split(";")):
        if number > wanted:
            return
        start = 0
        for piece in filter(None, pieces.split(",")):
            step, *origin = _numbers(piece)
            start += step
            if not origin:
                continue
            source, line, column = source + origin[0], line + origin[1], column + origin[2]
            if number == wanted:
                yield start, source, line, column


@lru_cache(maxsize=256)
def _origin(file: str, line: int, column: int) -> str | None:
    """``/static/ts/ui/tray.ts:12:5`` for a place in a bundled file, counted from 1; None without its map."""
    try:
        source_map = json.loads((assets.DIST / f"{file}.map").read_text("utf-8"))
    except OSError:
        return None  # a page opened before the server was upgraded
    found = None
    for start, source, at_line, at_column in _segments(source_map["mappings"], line - 1):
        if start > column - 1:
            break
        found = f"{source_map['sources'][source].replace('../../../node_modules/', '/node_modules/').replace('../', '/static/')}:{at_line + 1}:{at_column + 1}"
    return found


def restore(stack: str) -> str:
    """``stack`` without the server's address, and each place in a bundled file replaced by that in its source."""
    return _PLACE.sub(
        lambda m: _origin(m["file"], int(m["line"]), int(m["column"])) or m[0],
        _ORIGIN.sub("", stack),
        count=_FRAMES,
    )


def script_frames(stack: str) -> list[str]:
    """``editor/drawing.ts:drawBox`` for each frame of a restored stack in VisioFirm's own scripts."""
    frames = []
    for match in _FRAME.finditer(stack):
        # Its place below static/ts: files in two folders may have one name.
        own = re.match(r"/static/(?:ts|dist)/(.+)", match["url"])
        if own:
            function = _BUILT.sub("", match["fn"] or match["ffn"] or "?")
            frames.append(f"{_BUILT.sub('', own[1])}:{function}")
    return frames[:8]
