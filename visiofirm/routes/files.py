"""The images and videos of the projects, for a signed-in browser."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response

from visiofirm.accounts.access import authorise_project
from visiofirm.accounts.security import get_current_user_from_cookie
from visiofirm.accounts.user import User
from visiofirm.config import PROJECTS_FOLDER, get_settings
from visiofirm.errors import AuthorizationFailed, NotFound
from visiofirm.storage import served_file

router = APIRouter()


@router.get("/projects/{filename:path}")
async def serve_project_file(
    request: Request,
    filename: str,
    current_user: Annotated[User, Depends(get_current_user_from_cookie)],
) -> Response:
    """Serve an image or video out of a project folder.

    Authorisation and path containment happen here regardless of who
    performs the transfer: with ``media_accel_prefix`` set, nginx does the
    I/O via X-Accel-Redirect, so the files stay unreachable without a
    session but never occupy the event loop.

    The path is resolved before containment is checked, so "..", symlinks
    and percent-encoded separators cannot escape the projects root --
    unauthenticated GET /projects/../../etc/passwd used to return the file.
    """
    root = Path(PROJECTS_FOLDER).resolve()
    try:
        file_path = (root / filename).resolve()
        relative = file_path.relative_to(root)
    except (ValueError, OSError):
        raise NotFound("File not found", path=filename[:120]) from None
    # The first path segment is the project folder; a session alone is not
    # enough to read another organisation's pixels. Asked before the file is
    # looked for, so that nobody else can have the object storage searched.
    try:
        if len(relative.parts) < 2:
            raise NotFound("File not found")
        await run_in_threadpool(authorise_project, relative.parts[0], current_user.id, write=False)
    except (NotFound, AuthorizationFailed):
        raise NotFound("File not found", path=filename[:120]) from None
    if not await served_file(file_path):
        raise NotFound("File not found", path=filename[:120])
    return _sent(request, file_path, relative)


def _sent(request: Request, file: Path, relative: Path) -> Response:
    settings = get_settings()
    stat = file.stat()
    etag = f'"{int(stat.st_mtime)}-{stat.st_size}"'
    headers = {"ETag": etag, "Cache-Control": f"private, max-age={settings.media_max_age}"}

    # Project media is immutable for the life of a filename, so a
    # revalidation should cost a 304 rather than the whole file. The
    # previous handler sent an ETag but never honoured If-None-Match, so
    # every thumbnail was re-downloaded on every navigation.
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    if settings.media_accel_prefix:
        # Percent-encoded: headers are latin-1, so a raw "café.jpg" would
        # reach nginx as mojibake and a CJK name would raise outright.
        target = quote(relative.as_posix())
        headers["X-Accel-Redirect"] = f"{settings.media_accel_prefix.rstrip('/')}/{target}"
        return Response(status_code=200, headers=headers)
    return FileResponse(file, headers=headers)
