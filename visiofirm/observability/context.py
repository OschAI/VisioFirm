"""The request id: taken from ``X-Request-ID`` or made, carried in a context variable.

The middleware sets it before any route runs, so every log record written while
the request is served (handlers, services, the thread pool FastAPI runs sync
routes in) carries it, and it echoes the id back on the response. It also
counts requests and server errors per hour, for the error rate on the
Incidents page.
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable
from contextvars import ContextVar

from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from visiofirm.version import __version__

HEADER = "X-Request-ID"
_HEADER_BYTES = HEADER.lower().encode()
# On every answer, so that a page opened before an upgrade can tell: static/ts/core/version.ts.
_VERSION = (b"x-visiofirm-version", __version__.encode())
# What we accept from a client or a proxy: anything else is replaced, so a
# header cannot smuggle text into the logs.
_VALID = re.compile(r"[A-Za-z0-9._-]{8,64}")

_request_id: ContextVar[str | None] = ContextVar("visiofirm_request_id", default=None)


def current_request_id() -> str | None:
    return _request_id.get()


def bind_request_id(value: str | None) -> None:
    """Set the id outside a request: a job's thread carries the id of the request that started it."""
    _request_id.set(value)


def new_request_id() -> str:
    return uuid.uuid4().hex[:16]


class _HourlyCounts:
    """Requests and server errors in the last 24 hours, by hour, in this process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hours: deque[list[int]] = deque(maxlen=24)  # [hour, requests, errors]

    def add(self, status: int) -> None:
        hour = int(time.time() // 3600)
        with self._lock:
            if not self._hours or self._hours[-1][0] != hour:
                self._hours.append([hour, 0, 0])
            self._hours[-1][1] += 1
            if status >= 500:
                self._hours[-1][2] += 1

    def last_day(self) -> tuple[int, int]:
        """(requests, server errors) in the last 24 hours."""
        since = int(time.time() // 3600) - 23
        with self._lock:
            kept = [h for h in self._hours if h[0] >= since]
        return sum(h[1] for h in kept), sum(h[2] for h in kept)


REQUESTS = _HourlyCounts()


ErrorAnswer = Callable[[Request, Exception], Awaitable[Response]]


class RequestIdMiddleware:
    """Pure ASGI, so the id is set in the request's own context rather than a child task's.

    It also answers unexpected errors with ``on_error``. Left to Starlette's
    outermost handler, the error would be answered and then raised again into
    the server, which drops the connection: a client could lose the answer
    that names the incident.
    """

    def __init__(self, app: ASGIApp, on_error: ErrorAnswer) -> None:
        self.app = app
        self.on_error = on_error

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given = dict(scope["headers"]).get(_HEADER_BYTES, b"").decode("latin-1")
        request_id = given if _VALID.fullmatch(given) else new_request_id()
        _request_id.set(request_id)
        # The error handlers read these.
        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        state["started"] = time.perf_counter()

        started = False

        async def send_with_id(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message.setdefault("headers", [])
                message["headers"] = [
                    *(h for h in message["headers"] if h[0].lower() != _HEADER_BYTES),
                    (_HEADER_BYTES, request_id.encode()),
                    _VERSION,
                ]
                REQUESTS.add(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception as exc:
            if started:  # too late to answer: the server closes the connection
                raise
            response = await self.on_error(Request(scope), exc)
            await response(scope, receive, send_with_id)
