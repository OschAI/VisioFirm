"""A small in-process event bus.

Core emits what happened (``annotations.saved``, ``predictions.accepted``,
``commit.created`` ...); plugins subscribe, so core code never imports them
and pays nothing when they are absent.

Subscribers run synchronously and in order, and a failing subscriber is logged
and skipped: an audit sink that is down must not fail an annotator's save.
Inside :func:`visiofirm.db.engine.atomic` they run once the block is stored,
so nothing is announced that was rolled back.
"""

from __future__ import annotations

import fnmatch
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from visiofirm import actor as actor_context
from visiofirm.db.engine import after_commit, connection

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Event:
    action: str
    project_id: int | None = None
    org_id: int | None = None
    target: str | None = None
    details: dict[str, object] = field(default_factory=dict)
    user_id: int | None = None
    actor: str = "human"
    session_id: str | None = None
    ip: str | None = None
    channel: str = "system"
    ts: datetime = field(default_factory=lambda: datetime.now(UTC))


Subscriber = Callable[[Event], None]
_subscribers: list[tuple[str, Subscriber]] = []


def subscribe(pattern: str, handler: Subscriber) -> None:
    """Call ``handler`` for every event whose action matches ``pattern`` (glob)."""
    _subscribers.append((pattern, handler))


def unsubscribe(handler: Subscriber) -> None:
    _subscribers[:] = [(p, h) for p, h in _subscribers if h is not handler]


def emit(
    action: str,
    *,
    project_id: int | None = None,
    org_id: int | None = None,
    target: str | None = None,
    **details: object,
) -> Event:
    who = actor_context.current()
    if org_id is None and project_id is not None:
        org_id = _org_of(project_id)
    event = Event(
        action=action,
        project_id=project_id,
        org_id=org_id,
        target=target,
        details=details,
        user_id=who.user_id,
        actor=who.kind,
        session_id=who.session_id,
        ip=who.ip,
        channel=who.via,
    )
    after_commit(lambda: _deliver(event))
    return event


def _deliver(event: Event) -> None:
    for pattern, handler in list(_subscribers):
        if fnmatch.fnmatchcase(event.action, pattern):
            try:
                handler(event)
            except Exception:  # noqa: BLE001 - one broken sink must not break a save
                logger.exception("Event subscriber %r failed on %s", handler, event.action)


def _org_of(project_id: int) -> int | None:
    from sqlalchemy import select

    from visiofirm.db.tables import project

    with connection() as conn:
        return conn.execute(select(project.c.org_id).where(project.c.id == project_id)).scalar_one_or_none()
