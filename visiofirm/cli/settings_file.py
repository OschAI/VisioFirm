"""Reading and writing the configuration file the CLI manages.

A flat ``KEY=value`` file in the cache directory, which
:class:`visiofirm.config.Settings` loads ahead of the environment. Keeping it
flat means an operator can read it, edit it, or delete it to start again --
and that setting one variable in the environment still overrides it.
"""

from __future__ import annotations

import io
import os
import re
from pathlib import Path

from dotenv.parser import parse_stream

from visiofirm.cli.arguments import UsedWrongly
from visiofirm.cli.whole import locked, written_whole
from visiofirm.config import Settings, get_settings, managed_config_file, stored_in
from visiofirm.core.addresses import shown_setting
from visiofirm.errors import VisioFirmError

HEADER = (
    "# VisioFirm configuration, written by `visiofirm config set` and `visiofirm setup`.\n"
    "# Environment variables of the same name take precedence over this file.\n"
)


# KEY = value  # comment
_ASSIGNMENT = re.compile(
    r"""(?P<name>\s*(?:export\s+)?(?:'[^']+'|[^=\#\s]+)\s*=[^\S\r\n]*)
        (?:'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|[^\r\n]*?)
        (?P<rest>(?:[^\S\r\n]*(?<=\s)\#[^\r\n]*)?[^\S\r\n]*(?:\r\n|\n|\r)?)""",
    re.VERBOSE | re.DOTALL,
)


def known_keys() -> dict[str, str]:
    """Every settable key, mapped to its description."""
    return {
        f"VISIOFIRM_{name.upper()}": (field.description or "")
        for name, field in Settings.model_fields.items()
        if name != "database_url_override"
    } | {"VISIOFIRM_DATABASE_URL": Settings.model_fields["database_url_override"].description or ""}


def shown(key: str, value: str) -> str:
    """A setting as the terminal may show it: no secret, and in an address no password and no query's values."""
    if key in ("VISIOFIRM_SECRET_KEY", "VISIOFIRM_SENTRY_DSN") and value != "None":
        return "(set)"
    return shown_setting(key, value)


def read() -> dict[str, str]:
    """The settings in the file, by their names in capitals."""
    return {
        key.upper(): value for key, value in stored_in(managed_config_file()).items() if value is not None
    }


def update(changes: dict[str, str]) -> Path:
    """Change the lines of these keys and no other; an empty value takes the key away.

    The file can hold a database password and the session signing key, so only its owner may read it.
    What this process does next goes by the new settings.
    """
    path = managed_config_file()
    target = path.resolve()  # where a link leads, so that it stays one
    if target.exists() and not os.access(target, os.W_OK):
        raise VisioFirmError("The configuration file is read-only, so nothing was changed", file=str(path))
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = target.with_name(f"{target.name}.lock")
    with locked(lock, "Another command is changing the settings: try again", wait=30):
        text = HEADER
        if target.exists():
            with target.open(encoding="utf-8", newline="") as file:
                text = file.read()
        with written_whole(target) as partial:
            with partial.open("w", encoding="utf-8", newline="") as file:
                file.write(_changed(text, changes))
            found = {key.upper(): value for key, value in stored_in(partial).items()}
            wrong = [key for key, value in changes.items() if (found.get(key) or "") != value]
            if wrong:
                raise UsedWrongly(
                    f"{', '.join(wrong)}: the file cannot hold this value, as it has a line break or ${{...}}. "
                    "Nothing was changed; the environment can hold it"
                )
    get_settings.cache_clear()
    return path


def _changed(text: str, changes: dict[str, str]) -> str:
    end = "\r\n" if "\r\n" in text else "\n"
    left = dict(changes)
    lines: list[str] = []
    for binding in parse_stream(io.StringIO(text, newline="")):
        line, key = binding.original.string, (binding.key or "").upper()
        if key not in changes:
            lines.append(line)
        elif left.get(key):
            lines.append(_with_value(line, left.pop(key)))
        else:  # taken away, or there a second time; the blank lines above it stay
            lines.append(line[: len(line) - len(line.lstrip())])
    text = "".join(lines)
    if text and not text.endswith(("\n", "\r")):
        text += end
    return text + "".join(f"{key}={_quoted(value)}{end}" for key, value in left.items() if value)


def _with_value(line: str, value: str) -> str:
    """The line with another value, its spelling and its comment kept."""
    parts = _ASSIGNMENT.fullmatch(line)
    if parts is None:  # a name alone, without a value
        name, end = line.rstrip(), line[len(line.rstrip()) :]
        return f"{name}={_quoted(value)}{end}"
    space = " " if parts["rest"].startswith("#") else ""
    return parts["name"] + _quoted(value) + space + parts["rest"]


def _quoted(value: str) -> str:
    if re.fullmatch(r"[\w./:@%+,=?&*~{}!;|<>()^\[\]-]*", value):
        return value
    return "'" + re.sub(r"([\\'])", r"\\\1", value) + "'"
