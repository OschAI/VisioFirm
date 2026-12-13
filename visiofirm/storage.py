"""Where project media lives.

By default media stays on local disk, and every path in the database is a local
path. A plugin may register an object-storage backend
(``registry.storage``) that keeps the bucket as the source of truth and local
disk as a cache: files written locally are uploaded with :func:`stored`, and
:func:`local_path` fetches a file back before anything opens it. Each replica
of a deployment then needs no shared volume.
"""

from __future__ import annotations

from pathlib import Path

from visiofirm.plugins import registry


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
