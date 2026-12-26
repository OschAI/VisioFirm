"""Which conversations have a turn running on this server, and waking those who wait for news of one."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

from visiofirm.db import agent_sessions
from visiofirm.errors import Conflict

BEAT_SECONDS = 10.0
_running: dict[str, threading.Event] = {}  # set once the turn is asked to stop
_lock = threading.Lock()
_wakeups: dict[str, threading.Condition] = {}


def is_running(session_id: str) -> bool:
    return session_id in _running


def stop_flag(session_id: str) -> threading.Event:
    """Set when the running turn of this session has to end."""
    return _running[session_id]


def news_of(session_id: str) -> threading.Condition:
    """Notified at every message and every change of status of the session."""
    with _lock:
        return _wakeups.setdefault(session_id, threading.Condition())


def wake(session_id: str) -> None:
    news = news_of(session_id)
    with news:
        news.notify_all()


def busy(*, stopping: bool) -> Conflict:
    """Why no turn can start now."""
    if stopping:
        return Conflict(
            "This session is being stopped; send it again once the step it is on (a tool or the model) has ended"
        )
    return Conflict("This session is already running")


@contextmanager
def claimed(session_id: str) -> Iterator[None]:
    """Hold the session for the turn the block starts; a block that fails gives it back.

    What the block reads stays true until its turn runs, as no other request gets in.
    """
    with _lock:
        turn = _running.get(session_id)
        if turn is not None:
            raise busy(stopping=turn.is_set())
        _running[session_id] = threading.Event()
    try:
        yield
    except BaseException:
        release(session_id)
        raise


@contextmanager
def beating(session_id: str) -> Iterator[None]:
    """While the block runs, tell the other servers now and then that the session's turn is at work here.

    What another server was told meanwhile, to stop it, is heard then.
    """
    over, stopping = threading.Event(), stop_flag(session_id)

    def beat() -> None:
        while not over.wait(BEAT_SECONDS):
            if agent_sessions.beat(session_id) == "stopping":
                stopping.set()

    teller = threading.Thread(target=beat, name="agent-chat-beat", daemon=True)
    teller.start()
    try:
        yield
    finally:
        over.set()
        teller.join()


def stop(session_id: str) -> bool:
    """Ask the session's turn to end; False when it has none on this server."""
    with _lock:
        flag = _running.get(session_id)
    if flag is not None:
        flag.set()
    return flag is not None


def release(session_id: str) -> None:
    with _lock:
        _running.pop(session_id, None)
    wake(session_id)
