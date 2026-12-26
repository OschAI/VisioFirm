"""``visiofirm support-bundle``: one redacted zip to attach to a bug report.

It holds what a maintainer asks for first -- versions, the platform, settings,
the open incidents and the logs -- and none of what must not leave: tokens,
passwords, e-mail addresses, the cache and home folders and media file names
are taken out of every file, and secret settings are left out entirely.
"""

from __future__ import annotations

import json
import platform
import zipfile
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

from pydantic import JsonValue, SecretStr

from visiofirm.config import Settings
from visiofirm.core.addresses import shown_setting
from visiofirm.db.schema import current_revision
from visiofirm.observability.incidents import reading
from visiofirm.observability.logs import LOG_FILE
from visiofirm.observability.redact import map_strings, redact_public
from visiofirm.version import __version__

# The newest logs first, up to this much before compression.
LOG_BUDGET = 50 * 1024 * 1024
_PACKAGES = (
    "fastapi",
    "uvicorn",
    "sqlalchemy",
    "alembic",
    "pydantic",
    "torch",
    "torchvision",
    "transformers",
    "ultralytics",
    "opencv-contrib-python-headless",
    "redis",
    "psycopg",
    "sentry-sdk",
    "opentelemetry-sdk",
)
README = """VisioFirm support bundle
=======================

about.json       versions, platform and settings (secret settings left out)
incidents.json   open incidents, each with its latest event
logs/            visiofirm.jsonl and its rotations, newest first

Tokens, passwords, e-mail addresses, the cache and home folders and media
file names were removed from every file. Read it before you share it.
"""


def _version(package: str) -> str | None:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def _settings(settings: Settings) -> dict[str, JsonValue]:
    shown: dict[str, JsonValue] = {}
    for name, value in settings.model_dump().items():
        if value is None or isinstance(value, bool | int | float):
            shown[name] = value
        elif isinstance(value, SecretStr):
            shown[name] = "<set>"
        else:
            shown[name] = redact_public(shown_setting(name, str(value)), settings.cache_dir)
    shown["database"] = settings.database_kind
    return shown


def about(settings: Settings) -> dict[str, JsonValue]:
    return {
        "visiofirm": __version__,
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.release()} {platform.machine()}",
        "schema_revision": current_revision(),
        "packages": {p: _version(p) for p in _PACKAGES},
        "settings": _settings(settings),
        "written_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def _logs(folder: Path) -> list[Path]:
    """visiofirm.jsonl, then .1, .2...: newest first, within the budget."""
    chosen: list[Path] = []
    total = 0
    for path in sorted(folder.glob(f"{LOG_FILE}*"), key=lambda p: p.stat().st_mtime, reverse=True):
        total += path.stat().st_size
        if total > LOG_BUDGET and chosen:
            break
        chosen.append(path)
    return chosen


def _public(value: JsonValue, cache: Path) -> JsonValue:
    """Every string in ``value`` through :func:`redact_public`, before it is encoded and escaped."""
    return map_strings(value, lambda text: redact_public(text, cache))


def _log(text: str, cache: Path) -> str:
    lines = []
    for line in text.splitlines():
        try:
            lines.append(json.dumps(_public(json.loads(line), cache), ensure_ascii=False))
        except ValueError:
            lines.append(redact_public(line, cache))
    return "\n".join(lines) + "\n"


def write(target: Path, settings: Settings) -> Path:
    """Write the bundle to ``target`` and return it."""
    cache = settings.cache_dir
    open_ones: list[JsonValue] = []
    for listed in reading.list_incidents(status="open", limit=100):
        # Who it happened to, and their browser, stay on the server.
        found = reading.get_incident(listed.id).model_dump(
            mode="json", exclude={"latest": {"username", "user_agent"}}
        )
        open_ones.append(_public(found, cache))
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("README.txt", README)
        archive.writestr("about.json", json.dumps(about(settings), indent=2))
        archive.writestr("incidents.json", json.dumps(open_ones, indent=2, ensure_ascii=False))
        for path in _logs(settings.logs_dir):
            archive.writestr(
                f"logs/{path.name}", _log(path.read_text(encoding="utf-8", errors="replace"), cache)
            )
    return target


def default_name() -> str:
    return f"visiofirm-support-{datetime.now(UTC):%Y%m%d-%H%M%S}.zip"
