"""What the commands have in common in what they take."""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TypeAlias, TypeVar, overload

from pydantic import JsonValue, TypeAdapter, ValidationError

from visiofirm.errors import VisioFirmError, problems_in

T = TypeVar("T")
N = TypeVar("N")
Commands: TypeAlias = "argparse._SubParsersAction[argparse.ArgumentParser]"


_LARGEST = 2**63 - 1  # of the ids a database counts


class UsedWrongly(VisioFirmError):
    """The command was given what it cannot work with; seen before anything is sent or changed."""


class CommandParser(argparse.ArgumentParser):
    """Takes options before, between and after the arguments: ``create Cars --type OCR a.png``.

    argparse alone refuses the file there, and which orders it takes depends on the version of Python. It
    reads a command's own words with ``parse_known_args``, and gives the parsers of commands their parent's class.
    """

    _mixing = False

    @overload
    def parse_known_args(
        self, args: Iterable[str] | None = None, namespace: None = None
    ) -> tuple[argparse.Namespace, list[str]]: ...
    @overload
    def parse_known_args(self, args: Iterable[str] | None, namespace: N) -> tuple[N, list[str]]: ...
    @overload
    def parse_known_args(self, *, namespace: N) -> tuple[N, list[str]]: ...
    def parse_known_args(
        self, args: Iterable[str] | None = None, namespace: N | None = None
    ) -> tuple[N | argparse.Namespace, list[str]]:
        # The intermixed way calls this again where Python is older, and does not go with commands of commands.
        if self._mixing or self._subparsers is not None:
            return super().parse_known_args(args, namespace)
        self._mixing = True
        try:
            return self.parse_known_intermixed_args(args, namespace)
        finally:
            self._mixing = False


def common(parser: argparse.ArgumentParser, project: bool = True) -> None:
    """--server and --project, as every command that talks to a server takes them."""
    parser.add_argument("--server", help="Server URL (default: the one you last signed in to).")
    if project:
        parser.add_argument("--project", help="Project (default: the clone you are in).")


def waits(
    parser: argparse.ArgumentParser,
    no_wait: str = "Print the job's id and return at once.",
    as_json: str | None = "Print the job as the API returns it.",
) -> None:
    """--no-wait and --json, of a command that starts a job."""
    parser.add_argument("--no-wait", action="store_true", help=no_wait)
    parser.add_argument("--json", action="store_true", help=as_json)


def group(sub: Commands, name: str, help_text: str) -> Commands:
    """A command that is only a name for others: ``visiofirm users add``."""
    parser = sub.add_parser(name, help=help_text)
    return parser.add_subparsers(dest="action", metavar="<action>", required=True)


def words(text: str | None) -> list[str] | None:
    """A comma-separated option's values; None when the option was left out."""
    return None if text is None else [part.strip() for part in text.split(",") if part.strip()]


def number(text: str | None, what: str) -> int:
    """The id a command was given among its words."""
    if text is None or not text.isdecimal() or int(text) > _LARGEST:
        raise UsedWrongly(f"{what} needs an id, as the list shows it")
    return int(text)


def key_of(text: str) -> str:
    """A key that goes into an address, where ``columns/..`` would mean the project that has them."""
    if text.strip() in ("", ".", ".."):
        raise UsedWrongly(f"'{text}' is not a key: the list shows them")
    return text


def _assignment(text: str) -> tuple[str, JsonValue]:
    """``key=value``, the value read as JSON when it is JSON (0.5, true) and as text otherwise."""
    key, sep, raw = text.partition("=")
    if not sep or not key.strip():
        raise UsedWrongly("Write it as KEY=value", got=text)
    return key.strip(), json_or_text(raw)


def json_or_text(raw: str) -> JsonValue:
    try:
        value: JsonValue = json.loads(raw)
    except json.JSONDecodeError:
        return raw
    return value


def assignments(texts: Sequence[str]) -> dict[str, JsonValue]:
    """Repeated ``KEY=value`` options as a mapping."""
    return dict(map(_assignment, texts))


def read_as(path: str, kind: TypeAdapter[T]) -> T:
    """The JSON object a file holds, which has to be of this kind."""
    data = read_json(path)
    try:
        return kind.validate_python(data)
    except ValidationError as exc:
        raise UsedWrongly(
            "The file does not hold what it should", file=path, problems=problems_in(exc)
        ) from exc


def read_json(path: str) -> dict[str, JsonValue]:
    """The JSON object a file holds."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise UsedWrongly("Could not read the JSON file", file=path, reason=str(exc)) from exc
    if not isinstance(data, dict):
        raise UsedWrongly("The file must hold a JSON object", file=path)
    return data
