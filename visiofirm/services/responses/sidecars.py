"""The files of metadata that an upload may have beside its media."""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable, Mapping
from pathlib import Path

from pydantic import JsonValue

from visiofirm.core.fields import is_nested_over
from visiofirm.errors import LimitExceeded, ValidationFailed
from visiofirm.services.responses.metadata import checked_meta

META_FILENAMES = frozenset({"metadata.json", "metadata.csv", "meta.json", "meta.csv"})
# The ending of a file that is about the one item it is named after: clip.meta.json.
_OF_ONE = (".meta.json", ".meta.csv")
# What the name of an item can be called, the first of them that a row has.
_NAME_KEYS = ("filename", "file", "item", "name", "image", "video")

# Lists and objects in each other.
_MOST_LEVELS = 100

_ByName = dict[str, dict[str, JsonValue]]


def is_meta_file(path: Path) -> bool:
    name = path.name.lower()
    return name in META_FILENAMES or name.endswith(_OF_ONE)


def parse_metadata_file(path: Path) -> _ByName:
    """The metadata in a file, by the name of the item it is of."""
    if path.suffix.lower() == ".csv":
        return _csv_meta(path)
    return _json_meta(path)


def _item_of(path: Path) -> str | None:
    """The one item that a file is about, by the file's name."""
    ending = next((ending for ending in _OF_ONE if path.name.lower().endswith(ending)), None)
    return path.name[: -len(ending)] if ending else None


# ------------------------------------------------------------------------- CSV
def _csv_meta(path: Path) -> _ByName:
    try:
        with path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            columns = reader.fieldnames
            rows = [{key: value for key, value in row.items() if key is not None} for row in reader]
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise ValidationFailed("Metadata CSV could not be read", file=path.name, cause=str(exc)) from None
    if columns is None:
        return {}
    name_column = next((column for column in columns if column.strip().lower() in _NAME_KEYS), None)
    if name_column is not None:
        named = (((row.pop(name_column) or "").strip(), row) for row in rows)
        return {name: checked_meta(_filled(row), file=path.name) for name, row in named if name}
    item = _item_of(path)
    if item is None:
        raise ValidationFailed("A metadata CSV needs a filename column", file=path.name, columns=columns)
    meta = checked_meta(_filled(rows[0]) if rows else {}, file=path.name)
    return {item: meta} if meta else {}


def _filled(row: Mapping[str, str | None]) -> dict[str, JsonValue]:
    """The cells of a row that have something in them."""
    return {key.strip(): text for key, value in row.items() if (text := (value or "").strip())}


# ------------------------------------------------------------------------ JSON
def _json_meta(path: Path) -> _ByName:
    try:
        raw: JsonValue = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValidationFailed("Metadata JSON could not be read", file=path.name, cause=str(exc)) from None
    except RecursionError:
        raise _too_deep(path) from None
    if is_nested_over(raw, _MOST_LEVELS):
        raise _too_deep(path)
    rows = raw.get("items") if isinstance(raw, dict) else raw
    if isinstance(raw, dict):
        item = _item_of(path)
        # A file about one item is that item's metadata, whatever it has as a value: only
        # {"items": [...]} with no other key is a list of rows.
        if item is not None and not (len(raw) == 1 and isinstance(rows, list)):
            return {item: checked_meta(raw, file=path.name)}
        if not isinstance(rows, list):
            of_items = {name: meta for name, meta in raw.items() if isinstance(meta, dict)}
            return {name: checked_meta(meta, file=path.name) for name, meta in of_items.items()}
    if not isinstance(rows, list):
        raise ValidationFailed(
            "A metadata JSON file is an object of filename -> metadata or a list of rows", file=path.name
        )
    return _of_rows(rows, path)


def _too_deep(path: Path) -> LimitExceeded:
    return LimitExceeded("Metadata JSON is nested too deep", file=path.name, limit=_MOST_LEVELS)


def _of_rows(rows: Iterable[JsonValue], path: Path) -> _ByName:
    found: _ByName = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = next((row[key] for key in _NAME_KEYS if isinstance(row.get(key), str)), None)
        if isinstance(name, str):
            meta = {key: value for key, value in row.items() if key not in _NAME_KEYS}
            found[name] = checked_meta(meta, file=path.name)
    return found
