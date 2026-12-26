"""Values out of JSON and XML, which can be anything until they are looked at."""

from __future__ import annotations

import codecs
import json
import math
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import TypeVar

from visiofirm.core.fields import readable_text

Key = TypeVar("Key")
Entry = Mapping[str, object]
Pair = tuple[float, float]
_LINE_ENDS = re.compile(r"\r\n|\n|\r")
_FARTHEST = 1e9  # pixels from a picture's corner


class Unreadable(Exception):
    """A file that cannot be read as what it should be, and why, in words for the person who imports it."""


def _bytes_of(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise Unreadable(f"could not be read: {exc.strerror or exc}") from exc


def encoding_of(raw: bytes) -> str:
    """UTF-8, or the UTF-16 that a file says at its start that it is, as Windows programs save text."""
    return "utf-16" if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"


def text_of(path: Path) -> str:
    """What does not belong to the encoding is replaced; :func:`is_text` tells whether there was any."""
    raw = _bytes_of(path)
    return raw.decode(encoding_of(raw), errors="replace")


def rows_of(path: Path) -> list[str]:
    """Its lines, which end at a line end only: a text may have another mark that Python splits at."""
    return _LINE_ENDS.split(text_of(path))


def lines_of(path: Path) -> Iterator[str]:
    """The same, line by line, for who needs only the first or little of each."""
    try:
        with path.open("rb") as beginning:
            encoding = encoding_of(beginning.read(2))
        with path.open(encoding=encoding, errors="replace") as lines:
            yield from lines
    except OSError as exc:
        raise Unreadable(f"could not be read: {exc.strerror or exc}") from exc


def is_text(path: Path) -> bool:
    raw = _bytes_of(path)
    try:
        raw.decode(encoding_of(raw))
    except UnicodeDecodeError:
        return False
    return True


def json_of(path: Path) -> object:
    return json_in(text_of(path))


def json_in(text: str) -> object:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise Unreadable(f"malformed JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})") from exc
    except ValueError as exc:  # a whole number of thousands of digits
        raise Unreadable("malformed JSON: a number is too long") from exc
    except RecursionError as exc:
        raise Unreadable("malformed JSON: lists or objects too deep in each other") from exc


def xml_of(path: Path, what: str) -> ET.Element:
    """The root of the file, which should be ``what``, in the encoding that the file says it has."""
    try:
        return ET.fromstring(_bytes_of(path))
    except (ET.ParseError, ValueError, LookupError):
        pass  # it has another encoding than it says, or one that is not known
    try:
        return ET.fromstring(text_of(path))
    except (ET.ParseError, ValueError) as exc:
        raise Unreadable(f"not {what}: {exc}") from exc


def mapping(value: object) -> Entry:
    """An object of the file, or an empty one for anything else."""
    return value if isinstance(value, dict) else {}


def items(value: object) -> list[object]:
    """A list of the file, or an empty one for anything else."""
    return value if isinstance(value, list) else []


def number(value: object) -> float:
    """A number, also one written as text; raises ``ValueError`` for anything else."""
    if not isinstance(value, int | float | str):
        raise ValueError(f"not a number: {value!r:.40}")
    try:
        found = float(value)
    except OverflowError:
        raise ValueError("a number too large") from None
    if not math.isfinite(found):
        raise ValueError("not a number")
    return found


def is_within_reach(values: Iterable[float]) -> bool:
    """Whether every coordinate is a number, and one that a picture can have."""
    return all(abs(value) < _FARTHEST for value in values)  # which not-a-number is not


def names_in(found: Mapping[Key, str]) -> dict[Key, str]:
    """What a file calls its classes, as the look into an upload and the import both take it.

    Characters that no database can hold are left out. Names that differ in those only are one class then, as
    two of the same name are.
    """
    return {key: readable_text(name) for key, name in found.items()}


def numbers(value: object) -> list[float]:
    if not isinstance(value, list | tuple):
        raise ValueError("not a list of numbers")
    return [number(item) for item in value]


def pair(value: object) -> Pair:
    if not isinstance(value, list | tuple) or len(value) < 2:
        raise ValueError("a point is [x, y]")
    return number(value[0]), number(value[1])
