"""Names and text, as the text formats can hold them."""

from __future__ import annotations

import csv
import re
from io import StringIO

# What XML 1.0 has no way to write, escaped or not.
_NOT_XML = re.compile(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def one_token(name: str) -> str:
    """``name`` as one field of a space-separated row, never an empty one."""
    return "_".join(name.split()) or "_"


def xml_text(document: str) -> str:
    """``document`` without the characters that would leave it unreadable as XML."""
    return _NOT_XML.sub("", document)


def csv_row(*cells: object) -> str:
    """One line of CSV, in which a comma, quote or line break in a name stays in its column."""
    line = StringIO()
    # The writer quotes a cell holding any character of its terminator, so it is given both breaks.
    csv.writer(line, lineterminator="\r\n").writerow(cells)
    return line.getvalue().removesuffix("\r\n")


def value_text(value: object) -> str:
    """An attribute's value in a cell."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "|".join(str(item) for item in value)
    return str(value)
