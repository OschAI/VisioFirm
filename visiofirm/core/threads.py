"""Work that waits, done in a thread so that the event loop keeps answering everybody else."""

from __future__ import annotations

from collections.abc import Callable
from contextvars import copy_context
from typing import TypeVar

from anyio import CapacityLimiter, to_thread

Result = TypeVar("Result")
_UNSET = object()
# Kept for what has to answer while slow requests hold all the other threads: who is asking, ending a
# session, cancelling a job.
_KEPT = 6
_brief = CapacityLimiter(_KEPT)


def leave_room(connections: int) -> None:
    """Give ordinary requests so few threads that those kept find one of the database's connections."""
    to_thread.current_default_thread_limiter().total_tokens = connections - _KEPT


async def in_thread(work: Callable[[], Result]) -> Result:
    """What ``work``, which is brief, returns; what it sets in context variables holds here after it.

    It has threads of its own, and does not queue behind slow requests.
    A thread gets a copy of the context, so that who is acting, or what a plugin's check notes, would be
    forgotten once it ends.
    """
    context = copy_context()
    done = await to_thread.run_sync(context.run, work, limiter=_brief)
    for variable, value in context.items():
        if variable.get(_UNSET) is not value:
            variable.set(value)
    return done
