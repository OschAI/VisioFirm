"""Where project media lives.

By default media stays on local disk, and every path in the database is a local
path. A plugin may register an object-storage backend
(``registry.storage``) that keeps the bucket as the source of truth and local
disk as a cache: files written locally are uploaded with :func:`stored`, and
:func:`local_path` fetches a file back before anything opens it. Each replica
of a deployment then needs no shared volume.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from visiofirm.plugins import registry

if TYPE_CHECKING:  # pragma: no cover - typing only
    from visiofirm.db.repository import ProjectRepository


@contextmanager
def atomic_write(target: Path) -> Iterator[Path]:
    """A file to write ``target`` into, renamed over it once complete, so no reader sees half of it."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(f".{uuid.uuid4().hex}.part")
    try:
        yield partial
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)


def local_path(path: str | Path) -> str:
    """A local file for ``path``, fetched from object storage if needed."""
    backend = registry.storage
    if backend is not None and not Path(path).is_file():
        backend.fetch(str(path))
    return str(path)


def stored(path: str | Path) -> None:
    """Tell the backend a new file was written under the projects folder."""
    if registry.storage is not None:
        registry.storage.upload(str(path))


def removed(path: str | Path) -> None:
    if registry.storage is not None:
        registry.storage.delete(str(path))


def thumbnail_path(repo: ProjectRepository, image_id: int) -> Path:
    return repo.root / "thumbnails" / f"{image_id}.webp"
