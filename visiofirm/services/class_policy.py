"""The hook a class-governance plugin uses to gate class edits.

By default an editor changes classes freely. With ``class_governance``
enabled and a project's class list locked, a change becomes a request an
owner approves; this module only asks.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from visiofirm.db.repository import ProjectRepository

# (repo, action, payload) -> None, or raise to refuse / defer the change.
CHECKS: list[Callable[[ProjectRepository, str, dict[str, Any]], None]] = []


def check_class_change(repo: ProjectRepository, action: str, payload: dict[str, Any]) -> None:
    for check in CHECKS:
        check(repo, action, payload)
