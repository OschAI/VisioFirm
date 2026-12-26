"""Keeping secrets and personal data out of incidents, logs and support bundles.

:func:`redact` runs on everything before it is stored: tokens, passwords,
keys in URLs and e-mail addresses go. :func:`redact_public` goes further for
text that leaves the install (a GitHub issue, a support bundle): it also
hides the cache folder, the home folder and media file names.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path, PurePath, PureWindowsPath

from pydantic import JsonValue

from visiofirm.core.addresses import shown_in

# An address may stand in JSON or in another address, once or twice: with a backslash before each slash, with
# slashes by their number, or percent-encoded.
_SLASH = r"(?:\\{0,4}/|\\{1,4}u002F|%(?:25){0,2}2F)"
_ROOT = rf"\.?(?:(?::|%(?:25){{0,2}}3A)\d{{1,5}})?{_SLASH}"
_CHATS = "|".join(
    (
        rf"hooks\.slack(?:-gov)?\.com{_ROOT}",
        rf"(?:[\w-]{{1,63}}\.)?discord(?:app)?\.com{_ROOT}api{_SLASH}(?:v\d+{_SLASH})?webhooks{_SLASH}",
        rf"chat\.googleapis\.com{_ROOT}",
        # Teams: its connectors, and the workflows that took their place.
        rf"[\w-]{{1,63}}\.webhook\.office\.com{_ROOT}",
        rf"outlook\.office(?:365)?\.com{_ROOT}webhook{_SLASH}",
        rf"[\w.-]{{1,200}}\.(?:logic\.azure|api\.powerplatform)\.com{_ROOT}",
    )
)
# ``icon@2x.png`` is a picture for screens of twice the density, ``cam1@front.jpg`` one of a camera.
_PICTURE = (
    r"(?i:[a-z0-9-]+|\d\.\dx[a-z0-9-]*)\.(?i:png|jpe?g|webp|gif|avif|heic|heif|bmp|tiff?|svg)"
    r"(?![A-Za-z0-9-]|\.[A-Za-z0-9])"
)

_RULES: list[tuple[re.Pattern[str], str]] = [
    # VisioFirm's own tokens, bearer credentials and JWTs.
    (re.compile(r"\b(?:vf[pso]|whsec)_[A-Za-z0-9_-]{8,}"), "<token>"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer <token>"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"), "<token>"),
    # sk-..., ghp_..., xoxb-... and other provider keys.
    (re.compile(r"\b(?:sk|pk|rk|ghp|gho|ghs|xox[abp])[-_][A-Za-z0-9_-]{16,}"), "<token>"),
    # What a chat takes messages by is in the path of its address, or in the key after it.
    (re.compile(rf"((?:(?<![\w-])|(?<=2F))(?:{_CHATS}))[^\s\"'<>,]+", re.IGNORECASE), r"\1<token>"),
    # Values a database driver or pydantic echoes back: anything, from a password hash to a session id.
    (
        re.compile(r"\[parameters: .*?\](?=\s*\(Background on this error|\s*\Z)", re.DOTALL),
        "[parameters: <redacted>]",
    ),
    (re.compile(r"\[parameters: (?!<redacted>\])[^\n]*"), "[parameters: <redacted>]"),
    (
        re.compile(r"input_value=(?:'[^']*'|\"[^\"]*\"|\{[^}]*\}|\[[^\]]*\]|\S+?)(?=, input_type=)"),
        "input_value=<redacted>",
    ),
    # password=..., "api_key": "...", token: ...
    (
        re.compile(
            r"""(?i)(["']?\b\w*?(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|authorization|"""
            r"""cookie|dsn|private[_-]?key)\b["']?\s*[:=]\s*)(["']?)[^\s"',;&}]+\2"""
        ),
        r"\1\2<redacted>\2",
    ),
    # From the start of a word only: from each of its letters, a picture quoted in an error took minutes.
    (
        re.compile(rf"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@(?!{_PICTURE})[A-Za-z0-9.-]+\.[A-Za-z]{{2,}}"),
        "<email>",
    ),
]

# Both from the start of a word only, too.
_MEDIA = re.compile(
    r"(?<![^\s/\\'\"<>|:*?])[^\s/\\'\"<>|:*?]+\.(jpe?g|png|webp|avif|bmp|tiff?|gif|mp4|avi|mov|mkv|ply|pcd|la[sz]|obj|glb|gltf|stl|npy)\b",
    re.IGNORECASE,
)
_SITE_PACKAGES = re.compile(r"(?<![^\s\"'])[^\s\"']*[/\\](?:site|dist)-packages[/\\]")
# Anyone's home folder, not only this process's: its name is usually a person's.
# On Windows that may hold spaces, and a path is written in any case, with either slash, or escaped.
_HOMES = re.compile(
    r"(?i:[a-z]:[/\\]{1,2}|\\{1,2})(?i:users)[/\\]{1,2}"
    r"(?:[^/\\:*?\"'<>|\r\n]{1,64}(?=[/\\])|[^/\\\s\"']+)"
    r"|(?:/home/|/Users/)[^/\\\s\"']+"
)


def map_strings(value: JsonValue, change: Callable[[str], str]) -> JsonValue:
    """``value`` with ``change`` applied to every string in it, at any depth."""
    if isinstance(value, str):
        return change(value)
    if isinstance(value, list):
        return [map_strings(v, change) for v in value]
    if isinstance(value, dict):
        return {k: map_strings(v, change) for k, v in value.items()}
    return value


def redact(text: str | None) -> str:
    """``text`` without secrets or e-mail addresses."""
    if not text:
        return ""
    text = shown_in(text)
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return text


@lru_cache(maxsize=8)
def _written(folder: PurePath) -> re.Pattern[str]:
    """Every way ``folder`` is written: a Windows path in any case, with either slash, or escaped."""
    if isinstance(folder, PureWindowsPath):
        parts = re.split(r"[/\\]+", str(folder).rstrip("/\\"))
        return re.compile(r"[/\\]+".join(map(re.escape, parts)), re.IGNORECASE)
    return re.compile(re.escape(str(folder)))


@lru_cache(maxsize=8)
def _resolved(folder: Path) -> Path:
    """``folder`` without links or Windows' short names, as stored media paths have it."""
    return folder.resolve()


def redact_public(text: str | None, cache_dir: Path | None = None) -> str:
    """:func:`redact`, then the cache and home folders, installed paths and media file names."""
    text = redact(text)
    if cache_dir is not None:
        for folder in (_resolved(cache_dir), cache_dir):
            text = _written(folder).sub("<cache>", text)
    home = Path.home()
    if home != Path(home.anchor):
        text = _written(home).sub("~", text)
    text = _SITE_PACKAGES.sub("", _HOMES.sub("~", text))
    return _MEDIA.sub(lambda m: f"<file>.{m.group(1).lower()}", text)
