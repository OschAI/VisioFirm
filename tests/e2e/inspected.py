"""Lets a page of a test server import the modules it runs, as ``/dev/js/<name>.js``.

They are entries of a build of their own, ``node tools/build.mjs --inspect <folder>``,
so the browser suites and the tutorials reach the page's own instances. A suite
that asks for none runs on the files that ship.

And what a suite holds the page's videos against: the server's own picture of a frame.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import Response

import visiofirm
from visiofirm import assets
from visiofirm.accounts.access import project_root
from visiofirm.db.engine import transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables.videos import video as video_table
from visiofirm.services.media.frame_image import extract_frame_image
from visiofirm.services.media.frame_times import clip_of


def create_app(folder: str | None) -> FastAPI:
    """VisioFirm on the build in ``folder``; without one, on what ships."""
    if not folder:
        return visiofirm.create_app()
    assets.DIST = Path(folder).resolve()
    scripts = json.loads((assets.DIST / "manifest.json").read_text("utf-8"))["scripts"]
    app = visiofirm.create_app()

    @app.get("/dev/js/{name:path}.js", include_in_schema=False)
    def module(name: str) -> Response:
        return Response(
            f'export * from "/static/dist/{scripts[name]["file"]}";', media_type="text/javascript"
        )

    @app.get("/dev/picture/{project}/{video_id}/{number}", include_in_schema=False)
    def picture_of_frame(project: str, video_id: int, number: int) -> Response:
        """The one that is tracked, exported and shown to an agent."""
        repo = ProjectRepository.open(project_root(project))
        record = repo.videos.get(video_id)
        image = extract_frame_image(clip_of(repo, record), number, record.width, record.height)
        return Response(image.getvalue(), media_type="image/jpeg")

    @app.post("/dev/video-of-before/{video_id}", include_in_schema=False)
    def video_of_before(video_id: int) -> dict[str, int]:
        """Make a video one that came in before the times of its pictures were stored."""
        with transaction() as connection:
            connection.execute(
                video_table.update().where(video_table.c.id == video_id).values(frame_times=None)
            )
        return {"video_id": video_id}

    return app
