"""The audit trail: who changed who may do what, and through which door.

An append-only table fed by the event bus. Only actions an administrator
answers for are kept -- invitations, memberships, sign-ups, disabled accounts,
administrators, tokens, install policy, projects moved or deleted -- not every
saved box, which the dataset history already records.
"""

from __future__ import annotations

from visiofirm import events
from visiofirm.db import audit as trail

AUDITED = (
    "invitation.*",
    "member.*",
    "org.*",
    "user.*",
    "token.*",
    "admin.*",
    "settings.*",
    "project.transferred",
    "project.deleted",
    "project.archived",
    "project.unarchived",
)


def record(event: events.Event) -> None:
    trail.add(
        trail.NewEntry(
            ts=event.ts,
            org_id=event.org_id,
            project_id=event.project_id,
            user_id=event.user_id,
            actor=event.actor,
            session_id=event.session_id,
            action=event.action,
            target=event.target,
            details=event.details,
            ip=event.ip,
            channel=event.channel,
        )
    )


_installed = False


def install() -> None:
    """Subscribe the trail to the bus, once per process."""
    global _installed
    if _installed:
        return
    for pattern in AUDITED:
        events.subscribe(pattern, record)
    _installed = True
