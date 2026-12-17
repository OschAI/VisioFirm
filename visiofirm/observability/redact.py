"""Keeping secrets and personal data out of incidents, logs and support bundles.

:func:`redact` runs on everything before it is stored: tokens, passwords,
keys in URLs and e-mail addresses go. :func:`redact_public` goes further for
text that leaves the install (a GitHub issue, a support bundle): it also
hides the cache folder, the home folder and media file names.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from pydantic import JsonValue

_RULES: list[tuple[re.Pattern[str], str]] = [
    # VisioFirm's own tokens, bearer credentials and JWTs.
    (re.compile(r"\bvf[pso]_[A-Za-z0-9_-]{8,}"), "<token>"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer <token>"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"), "<token>"),
    # sk-..., ghp_..., xoxb-... and other provider keys.
    (re.compile(r"\b(?:sk|pk|rk|ghp|gho|ghs|xox[abp])[-_][A-Za-z0-9_-]{16,}"), "<token>"),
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
    # user:password@ (or :password@, as Redis has it) in a URL: database, Redis, Sentry DSN.
    (re.compile(r"(\b[a-z][a-z0-9+.-]*://)[^/\s:@]*:[^/\s@]+@"), r"\1<credentials>@"),
    (re.compile(r"(\b[a-z][a-z0-9+.-]*://)[^/\s:@]+@"), r"\1<credentials>@"),
    # password=..., "api_key": "...", token: ...
    (
        re.compile(
            r"""(?i)(["']?\b\w*?(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|authorization|"""
            r"""cookie|dsn|private[_-]?key)\b["']?\s*[:=]\s*)(["']?)[^\s"',;&}]+\2"""
        ),
        r"\1\2<redacted>\2",
    ),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<email>"),
]

_MEDIA = re.compile(
    r"[^\s/\\'\"<>|:*?]+\.(jpe?g|png|webp|avif|bmp|tiff?|gif|mp4|avi|mov|mkv|ply|pcd|la[sz]|obj|glb|gltf|stl|npy)\b",
    re.IGNORECASE,
)
_SITE_PACKAGES = re.compile(r"[^\s\"']*[/\\](?:site|dist)-packages[/\\]")
# Anyone's home folder, not only this process's: its name is usually a person's.
_HOMES = re.compile(r"(?:/home/|/Users/|[A-Za-z]:\\(?:\\)?Users\\(?:\\)?)[^/\\\s\"']+")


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
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return text


def redact_public(text: str | None, cache_dir: Path | None = None) -> str:
    """:func:`redact`, then the cache and home folders, installed paths and media file names."""
    text = redact(text)
    if cache_dir is not None:
        text = text.replace(str(cache_dir), "<cache>")
    home = str(Path.home())
    if len(home) > 1:
        text = text.replace(home, "~")
    text = _SITE_PACKAGES.sub("", _HOMES.sub("~", text))
    return _MEDIA.sub(lambda m: f"<file>.{m.group(1).lower()}", text)
