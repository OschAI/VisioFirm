"""Reading and writing the configuration file the CLI manages.

A flat ``KEY=value`` file in the cache directory, which
:class:`visiofirm.config.Settings` loads ahead of the environment. Keeping it
flat means an operator can read it, edit it, or delete it to start again --
and that setting one variable in the environment still overrides it.
"""

from __future__ import annotations

from pathlib import Path

from visiofirm.config import Settings, managed_config_file

HEADER = (
    "# VisioFirm configuration, written by `visiofirm config set` and `visiofirm setup`.\n"
    "# Environment variables of the same name take precedence over this file.\n"
)


def known_keys() -> dict[str, str]:
    """Every settable key, mapped to its description."""
    return {
        f"VISIOFIRM_{name.upper()}": (field.description or "")
        for name, field in Settings.model_fields.items()
        if name != "database_url_override"
    } | {"VISIOFIRM_DATABASE_URL": Settings.model_fields["database_url_override"].description or ""}


def read() -> dict[str, str]:
    path = managed_config_file()
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def write(values: dict[str, str]) -> Path:
    """Replace the file with ``values``, sorted, and lock it down.

    It can hold a database password and the session signing key, so it is
    owner-readable only.
    """
    path = managed_config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f"{key}={value}\n" for key, value in sorted(values.items()) if value != "")
    path.write_text(HEADER + body, encoding="utf-8")
    path.chmod(0o600)
    return path


def update(changes: dict[str, str]) -> Path:
    """Merge ``changes`` into the file; an empty value removes the key."""
    values = read()
    for key, value in changes.items():
        if value == "":
            values.pop(key, None)
        else:
            values[key] = value
    return write(values)
