"""What a ref denotes right now, with the work nobody has committed."""

from __future__ import annotations

from visiofirm.core.versions import EMPTY, UNKNOWN, Content, blob_hash, canonical, to_annotations
from visiofirm.db.engine import (
    at_one_moment,
)
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation
from visiofirm.services.versions.contents import Version, contents_of, image_key, read_commit
from visiofirm.services.versions.refs import MAIN, resolve


def _working_contents(repo: ProjectRepository) -> dict[str, Content]:
    """``main``'s working tree: the live human annotations of each image that has some."""
    grouped = repo.annotations.by_image(predictions=False)
    names = repo.images.filenames(grouped)
    return {names[image_id]: canonical(items, UNKNOWN) for image_id, items in grouped.items() if items}


def read(repo: ProjectRepository, ref: str | None, *, image: str | None = None) -> Version:
    """What a ref denotes right now, including uncommitted work; of one image if it is named."""
    with at_one_moment():
        kind, sha = resolve(repo, ref)
        if kind != "working":
            return read_commit(repo, kind, ref, sha, image)
        contents = _working_contents(repo)
    images = {name: blob_hash(content) for name, content in contents.items()}
    return Version(kind, sha, images, {}, {images[name]: c for name, c in contents.items()}, None)


def manifest_of(repo: ProjectRepository, ref: str | None) -> dict[str, str]:
    """The images of :func:`read`, whose blobs are then stored for whoever loads them."""
    found = read(repo, ref)
    repo.blobs.store(found.live.values())
    return found.images


def annotations_at(repo: ProjectRepository, image_id: int, ref: str | None) -> list[Annotation]:
    """One image's human annotations as a ref sees them."""
    with at_one_moment():
        kind, sha = resolve(repo, ref)
        if kind == "working":
            return repo.annotations.of_image(image_id, predictions=False)
        key = image_key(repo.images.get(image_id).path)
        found = of_image(repo, read_commit(repo, kind, ref, sha, key), key)
    return [a for a in found if repo.bound_task is None or a.task_id == repo.bound_task.task_id]


def of_image(repo: ProjectRepository, version: Version, key: str) -> list[Annotation]:
    digest = version.images.get(key, EMPTY)
    return to_annotations(contents_of(repo, version, only=[digest])[digest])


def uncommitted(repo: ProjectRepository, branch: str = MAIN) -> int:
    """How many images differ from the branch head."""
    with at_one_moment():
        found = read(repo, branch)
        base = found.committed
        if found.kind == "working" and found.sha:
            base = read_commit(repo, "commit", None, found.sha, None).images
    now = found.images
    return sum(1 for k in set(base) | set(now) if base.get(k) != now.get(k))
