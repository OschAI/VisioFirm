"""Webhooks from the start of a server or a worker to its end."""

from __future__ import annotations

from collections.abc import Callable

from visiofirm import events
from visiofirm.services.webhooks import dispatching, queueing


def start(meanwhile: Callable[[], None] = lambda: None) -> None:
    """Send what is due, a restart's leftovers too, and call ``meanwhile`` at each look for more."""
    events.unsubscribe(queueing.on_event)  # started twice, it listens once
    events.subscribe("*", queueing.on_event)
    dispatching.begin(meanwhile)


def stop() -> None:
    """Stop listening and sending; what is still pending waits in its table."""
    events.unsubscribe(queueing.on_event)
    dispatching.end()
