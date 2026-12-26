"""A version as it is stored: the hash of each image's objects, and the tasks and classes they are of.

A commit made before VisioFirm 2.0, or by its beta, stored the images alone. Its version gets the project's
classes, whose numbers are what a model was trained with, and those only its objects name. Objects that name
no task are of its *home*, the project's oldest task then, which migration 0026 stored beside it.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass

from visiofirm.core.versions import EMPTY, UNKNOWN, Content, blob_hash, naming_their_task
from visiofirm.db.repository import ProjectRepository
from visiofirm.services.versions.refs import Denoted
from visiofirm.services.versions.tasks import VersionTasks, unpacked


def image_key(path: str) -> str:
    return os.path.basename(path)


@dataclass(frozen=True, slots=True)
class Version:
    kind: Denoted
    sha: str | None  # the commit it is, or for a branch and main the one it goes on from
    images: dict[str, str]  # image name -> hash of its objects
    committed: dict[str, str]  # the same without what was saved since the commit; not told for main
    live: dict[str, Content]  # by hash, the objects that nothing has stored
    tasks: VersionTasks | None  # what the commit stored


def read_commit(
    repo: ProjectRepository, kind: Denoted, ref: str | None, sha: str | None, image: str | None
) -> Version:
    """A commit, or the branch ``ref`` whose last commit it is; of one image if it is named."""
    committed, live, tasks = _stored(repo, sha, image) if sha else ({}, {}, None)
    saved = _saved(repo, ref, image) if kind == "branch" and ref else {}
    images = {name: digest for name, digest in (committed | saved).items() if digest != EMPTY}
    return Version(kind, sha, images, committed, live, tasks)


def _stored(
    repo: ProjectRepository, sha: str, image: str | None
) -> tuple[dict[str, str], dict[str, Content], VersionTasks | None]:
    """A commit's images, those objects that are not stored as they are read, and its tasks if it has them."""
    manifest, home = repo.commits.manifest(sha)
    images = {name: digest for name, digest in manifest.images.items() if image in (None, name)}
    if manifest.tasks is not None:
        return images, {}, unpacked(manifest.tasks)
    blobs = repo.blobs.load(images.values())
    live = {}
    for name, digest in images.items():
        content = naming_their_task(blobs[digest], UNKNOWN if home is None else home)
        images[name] = blob_hash(content)
        live[images[name]] = content
    return images, live, None


def _saved(repo: ProjectRepository, branch: str, image: str | None) -> dict[str, str]:
    """What was saved on a branch since its head's commit."""
    found = {image_key(path): digest for path, digest in repo.refs.saved(branch).items()}
    return {name: digest for name, digest in found.items() if image in (None, name)}


def contents_of(repo: ProjectRepository, *versions: Version, only: Iterable[str]) -> dict[str, Content]:
    """The objects behind the hashes ``only``, which are of these versions."""
    live = {digest: content for version in versions for digest, content in version.live.items()}
    return live | repo.blobs.load(set(only) - live.keys())
