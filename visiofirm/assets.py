"""The files a page loads: which one an entry of the front end is now, and how the browser keeps it.

``tools/build.mjs`` bundles the front end to ``static/dist``, with a hash of the
content in every name, and writes ``manifest.json`` beside it. Such a file never
changes, so a browser keeps it for good; every other static file is checked
before it is used again.
"""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

from markupsafe import Markup
from starlette.datastructures import Headers
from starlette.responses import FileResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from visiofirm.core.threads import in_thread

STATIC = Path(__file__).parent / "static"
DIST = STATIC / "dist"

HASHED = re.compile(r"-[A-Z0-9]{8}\.\w+(\.map)?$")
FOR_GOOD = "public, max-age=31536000, immutable"
# Without a Cache-Control a browser may reuse a file without asking, and after an
# upgrade run a new page against an old script. An unchanged one costs a 304.
CHECKED = "no-cache"
# Pictures, fonts and films are compressed as they are.
TEXT = {".js", ".css", ".svg", ".map", ".json"}


class BrokenBuild(RuntimeError):
    """The bundled front end is not there, or not whole: no page would work."""


class Manifest:
    """``script()`` and ``style()`` of the templates: the tags that load an entry of ``tools/build.mjs``."""

    def __init__(self, dist: Path) -> None:
        self._path = dist / "manifest.json"
        self._changed = 0
        self._read()

    def _read(self) -> None:
        path, dist = self._path, self._path.parent
        try:
            changed = path.stat().st_mtime_ns
            entries = json.loads(path.read_text("utf-8"))
            scripts = {name: (entry["file"], entry["chunks"]) for name, entry in entries["scripts"].items()}
            styles = {name: entry["file"] for name, entry in entries["styles"].items()}
        except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
            raise BrokenBuild(f"{path} is missing or damaged; run `npm run build`") from error
        files = {file for script, chunks in scripts.values() for file in (script, *chunks)}
        gone = sorted(file for file in files.union(styles.values()) if not (dist / file).is_file())
        if gone:
            raise BrokenBuild(
                f"{path} names files that are not there: {', '.join(gone)}; run `npm run build`"
            )
        # A script's chunks are named with it: found one inside the other, each level would cost a round trip.
        self.scripts = {
            name: Markup(
                "\n".join(
                    [
                        *(f'<link rel="modulepreload" href="/static/dist/{chunk}">' for chunk in chunks),
                        f'<script type="module" src="/static/dist/{file}"></script>',
                    ]
                )
            )
            for name, (file, chunks) in scripts.items()
        }
        self.styles = {
            name: Markup(f'<link rel="stylesheet" href="/static/dist/{file}">')
            for name, file in styles.items()
        }

        self._changed = changed

    def _look(self) -> None:
        """Read it again when it was built again, as by an upgrade under a running server."""
        try:
            if self._path.stat().st_mtime_ns != self._changed:
                self._read()
        except (OSError, BrokenBuild):
            pass  # A build is being written: the next page has it.

    def script(self, name: str) -> Markup:
        self._look()
        return self._tag("script", self.scripts, name)

    def style(self, name: str) -> Markup:
        self._look()
        return self._tag("style", self.styles, name)

    @staticmethod
    def _tag(kind: str, tags: dict[str, Markup], name: str) -> Markup:
        if name not in tags:
            raise LookupError(f"no {kind} is called {name!r}; there are {', '.join(sorted(tags))}")
        return tags[name]


def _takes_gzip(accepted: str) -> bool:
    """Whether an ``Accept-Encoding`` names gzip, and not to refuse it (``gzip;q=0``)."""
    return any(
        re.fullmatch(r"gzip(\s*;\s*q=(1.*|0\.0*[1-9]\d*))?", part.strip(), re.I)
        for part in accepted.split(",")
    )


class PackageFiles(StaticFiles):
    """The files of ``visiofirm/static``, compressed when they are text and kept as long as their name allows.

    They are read in the threads kept for what is brief: slow requests do not hold up a page's scripts.
    """

    def __init__(self, directory: Path) -> None:
        super().__init__(directory=directory)
        # Only a file under its own name is compressed and kept: a disk that ignores
        # case finds it under many more, which would each take memory.
        self._folder = directory
        self._changed = 0
        self._own: set[str] = set()
        self._compressed: dict[str, tuple[int, bytes]] = {}
        self.config_checked = True  # that the folder is there, which has just been seen

    def _is_own(self, path: str) -> bool:
        """Whether that is the name of a file; they are listed again when files came or went."""
        changed = self._folder.stat().st_mtime_ns
        if changed != self._changed:
            files = self._folder.rglob("*")
            self._own = {str(file.relative_to(self._folder)) for file in files if file.is_file()}
            self._changed = changed
        return path in self._own

    def _gzip(self, path: str, file: Path, changed: int) -> bytes:
        """The file as gzip, made once for each content: ``changed`` is its time in nanoseconds."""
        made = self._compressed.get(path)
        if made is None or made[0] != changed:
            made = self._compressed[path] = (changed, gzip.compress(file.read_bytes(), mtime=0))
        return made[1]

    def _read(self, path: str, scope: Scope) -> Response | None:
        """The whole file, or that it has not changed; None when there is none of this name."""
        asked = Headers(scope=scope)
        file, found = self.lookup_path(path) if self._is_own(path) else ("", None)
        if found is None:
            return None
        response = self.file_response(file, found, scope)
        if not isinstance(response, FileResponse):
            return response
        if Path(path).suffix not in TEXT or not _takes_gzip(asked.get("accept-encoding", "")):
            return Response(Path(file).read_bytes(), headers=response.headers)
        kept = {
            name: value
            for name, value in response.headers.items()
            if name not in ("content-length", "accept-ranges")
        }
        # The same content in other bytes, which a weak ETag says.
        kept |= {"etag": f"W/{kept['etag']}", "content-encoding": "gzip"}
        return Response(self._gzip(path, Path(file), found.st_mtime_ns), headers=kept)

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = None
        if scope["method"] == "GET" and "range" not in Headers(scope=scope):
            response = await in_thread(lambda: self._read(path, scope))
        if response is None:
            response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = FOR_GOOD if HASHED.search(path) else CHECKED
        if Path(path).suffix in TEXT:
            response.headers["Vary"] = "Accept-Encoding"
        return response
