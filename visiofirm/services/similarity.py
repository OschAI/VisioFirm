"""Image similarity with CLIP embeddings.

Each image gets one L2-normalised CLIP image embedding, stored as float32 bytes
(:data:`image_embedding`). Similarity is then a dot product, so "more like this
missed detection" and "images of a forklift" (a text query, embedded with
CLIP's text tower) are the same search, within one project.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np
from numpy.typing import NDArray
from PIL.Image import Image
from pydantic import JsonValue

from visiofirm.core.frame_address import is_frame
from visiofirm.core.pictures import read_rgb
from visiofirm.db import embeddings
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import ImageRecord
from visiofirm.errors import ValidationFailed
from visiofirm.services.jobs import Job, JobBackend, JobHandle
from visiofirm.services.skipping import NAMED, Skipped
from visiofirm.storage import BorrowedFiles

logger = logging.getLogger(__name__)
MODEL = "openai/clip-vit-base-patch32"
_lock = threading.Lock()
_model: Embedder | None = None


@dataclass(slots=True)
class Indexed:
    """What building the index did."""

    embedded: int = 0
    skipped: Skipped = field(default_factory=Skipped)

    @property
    def unreadable(self) -> list[str]:
        return self.skipped.names

    def report(self) -> dict[str, JsonValue]:
        """As the result of a job, which names the first of the unreadable images."""
        return {
            "embedded": self.embedded,
            "unreadable": len(self.unreadable),
            "unreadable_images": [*self.unreadable[:NAMED]],
        }


class Embedder(Protocol):
    """What turns pictures and texts into vectors of length one."""

    def images(self, pictures: Sequence[Image]) -> NDArray[np.float32]: ...
    def text(self, query: str) -> NDArray[np.float32]: ...


def embedder() -> Embedder:
    global _model
    with _lock:
        if _model is None:
            from visiofirm.inference.clip import ClipEmbedder

            _model = ClipEmbedder(MODEL)
        return _model


def embed_project(
    repo: ProjectRepository,
    *,
    batch: int = 16,
    progress: Callable[[float, str], None] | None = None,
    only_missing: bool = True,
) -> Indexed:
    """Compute embeddings for a project's still images; one that cannot be read is left out and named."""
    done = repo.embeddings.image_ids()
    targets = [
        r for r in repo.images.all() if not is_frame(r.path) and (not only_missing or r.image_id not in done)
    ]
    model = embedder()
    indexed = Indexed()
    with BorrowedFiles() as files:
        for start in range(0, len(targets), batch):
            opened: list[tuple[ImageRecord, Image]] = []
            for record in targets[start : start + batch]:
                try:
                    opened.append((record, read_rgb(files.path(record.path))))
                except (FileNotFoundError, ValidationFailed) as exc:  # the rest still get indexed
                    logger.warning("Not embedding unreadable image %s: %s", record.path, exc.__cause__ or exc)
                    indexed.unreadable.append(Path(record.path).name)
                    reason = exc.detail if isinstance(exc, ValidationFailed) else "Its file is gone"
                    indexed.skipped.reasons[reason] += 1
            if not opened:
                continue
            chunk = [record for record, _ in opened]
            vectors = model.images([picture for _, picture in opened])
            found = {record.image_id: v.tobytes() for record, v in zip(chunk, vectors, strict=True)}
            repo.embeddings.put(found, model=MODEL)
            indexed.embedded += len(chunk)
            if progress is not None:
                seen = indexed.embedded + len(indexed.unreadable)
                progress(
                    min(100.0, seen / max(1, len(targets)) * 100),
                    f"{seen}/{len(targets)}, {len(indexed.unreadable)} unreadable",
                )
    return indexed


def index_project(jobs: JobBackend, repo: ProjectRepository) -> Job:
    """Embed the images that have no embedding yet, in the background."""

    def work(handle: JobHandle) -> dict[str, JsonValue]:
        indexed = embed_project(repo, progress=handle.progress)
        indexed.skipped.tell(handle, indexed.embedded + len(indexed.unreadable))
        return indexed.report()

    return jobs.submit("embed", f"embed:{repo.folder}", work, project=repo.folder)


def load_vectors(project_ids: Sequence[int]) -> tuple[list[tuple[int, int, str]], NDArray[np.float32]]:
    """``[(image_id, project_id, path)]`` and the matrix of their embeddings."""
    rows = embeddings.of_projects(project_ids)
    if not rows:
        return [], np.zeros((0, 512), dtype=np.float32)
    meta = [(row.image_id, row.project_id, row.path) for row in rows]
    return meta, np.stack([np.frombuffer(row.vector, dtype=np.float32) for row in rows])


def search(
    project_ids: Sequence[int], *, image_id: int | None = None, text: str | None = None, k: int = 10
) -> list[dict[str, object]]:
    if (image_id is None) == (text is None):
        raise ValidationFailed("Give exactly one of image or text")
    meta, matrix = load_vectors(project_ids)
    if not meta:
        raise ValidationFailed("No embeddings yet: build the similarity index first")
    if image_id is not None:
        index = next((i for i, m in enumerate(meta) if m[0] == image_id), None)
        if index is None:
            raise ValidationFailed("That image has no embedding yet; rebuild the index", image_id=image_id)
        query = matrix[index]
    else:
        query = embedder().text(text or "")
    scores = matrix @ query
    order = np.argsort(-scores)
    out = []
    for i in order:
        if image_id is not None and meta[i][0] == image_id:
            continue
        out.append(
            {"image_id": meta[i][0], "project_id": meta[i][1], "path": meta[i][2], "score": float(scores[i])}
        )
        if len(out) >= k:
            break
    return out
