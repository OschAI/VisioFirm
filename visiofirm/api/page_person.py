"""A page works for the person it was made for.

One browser has one session cookie for all its tabs: after somebody else signed in
in another tab, an open page would read and save under their account. So every
request of a page names the person the page was made for, and here, before
anything is read or written, one that the cookie does not speak for is refused.
Requests with a token have no page, name nobody and pass.
"""

from __future__ import annotations

from urllib.parse import parse_qs

import jwt
from starlette.datastructures import Headers
from starlette.requests import Request, cookie_parser
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from visiofirm.accounts import sessions
from visiofirm.accounts.security import ALGORITHM, SECRET_KEY
from visiofirm.api.errors import error_response
from visiofirm.errors import AnotherAccount

HEADER = "X-VisioFirm-Page-User"
PARAMETER = "page_user"
"""The same in the address, for what sends no headers of its own: a form, and a beacon of a page that closes."""


def _of_cookie(headers: Headers) -> str | None:
    """The id of the account that the session cookie names; whether the session still lives is asked after."""
    token = cookie_parser(headers.get("cookie", "")).get(sessions.COOKIE)
    try:
        return str(jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])["sub"]) if token else None
    except (jwt.PyJWTError, KeyError):
        return None


def _is_anothers(scope: Scope) -> bool:
    headers = Headers(scope=scope)
    named = headers.get(HEADER)
    if named is None and PARAMETER.encode() in scope["query_string"]:
        named = parse_qs(scope["query_string"].decode("latin-1")).get(PARAMETER, [None])[-1]
    if named is None or "authorization" in headers:
        return False
    return _of_cookie(headers) not in (None, named)


class PagePersonMiddleware:
    """Refuses what a page sends for one person while another is signed in; and keeps pages out of other windows."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if _is_anothers(scope):
            request, refused = Request(scope), AnotherAccount()
            await error_response(request, refused.status_code, refused.as_payload())(scope, receive, send)
            return

        async def alone(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                if any(name.lower() == b"content-type" and b"text/html" in value for name, value in headers):
                    message["headers"] = [*headers, *_ALONE]
                    if not any(name.lower() == b"cache-control" for name, _ in headers):
                        message["headers"].append(_THEIRS)
            await send(message)

        await self.app(scope, receive, alone)


# No window that opened a page can move it to another address, nor a page the ones it opened; no other site
# can show one in a frame, to have a person press what they do not see.
_ALONE = [
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"content-security-policy", b"frame-ancestors 'self'"),
    (b"x-frame-options", b"SAMEORIGIN"),
]
# A page has its person's name and projects in it: no proxy on the way may keep it for the next one.
_THEIRS = (b"cache-control", b"private, no-cache")
