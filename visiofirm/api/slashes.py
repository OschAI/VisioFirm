"""An address with a slash too many, or one too few, is led to the right one only for a request that looks.

Browsers and clients take ``..`` out of an address before they ask: ``DELETE /projects/Cars/classes/..`` arrives
as ``DELETE /projects/Cars/``. Starlette would lead it on to ``/projects/Cars``, which is another deed.
"""

from __future__ import annotations

from fastapi import FastAPI
from starlette.datastructures import URL
from starlette.responses import RedirectResponse
from starlette.routing import Match
from starlette.types import Receive, Scope, Send

from visiofirm.errors import NotFound

LOOKS = ("GET", "HEAD")


def lead_only_who_looks(app: FastAPI) -> None:
    """Answer the addresses that no route has. The app is made with ``redirect_slashes=False``."""
    nothing_here = app.router.default

    async def answer(scope: Scope, receive: Receive, send: Send) -> None:
        other = _with_the_other_ending(scope) if scope["type"] == "http" else None
        if other is None or all(route.matches(other)[0] is Match.NONE for route in app.router.routes):
            await nothing_here(scope, receive, send)
        elif scope["method"] in LOOKS:
            await RedirectResponse(str(URL(scope=other)))(scope, receive, send)
        else:
            raise NotFound(
                "Nothing was changed: no address here ends like this one. Check its last part, "
                "a slash too many or too few, or a name that is only dots",
                path=scope["path"],
            )

    app.router.default = answer


def _with_the_other_ending(scope: Scope) -> Scope | None:
    path = scope["path"]
    bare = path.rstrip("/")
    return {**scope, "path": bare if path.endswith("/") else f"{path}/"} if bare else None
