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

import numpy as np
from PIL import Image
from PIL.Image import Image as PILImage
from sqlalchemy import delete, insert, select

from visiofirm.db.engine import connection, transaction
from visiofirm.db.repository import ProjectRepository
from visiofirm.db.tables import image, image_embedding
from visiofirm.domain import ImageRecord
from visiofirm.errors import ValidationFailed
from visiofirm.inference.hub import pretrained
from visiofirm.storage import local_path

logger = logging.getLogger(__name__)
MODEL = "openai/clip-vit-base-patch32"
_lock = threading.Lock()
_model = None


class Embedder:
    def __init__(self, model_id: str = MODEL, device: str = "auto") -> None:
        from transformers import CLIPModel, CLIPProcessor

        from visiofirm.inference.device import DevicePolicy

        self.policy = DevicePolicy.resolve(device)
        self.model = pretrained(CLIPModel, model_id).to(self.policy.torch_device).eval()
        self.processor = pretrained(CLIPProcessor, model_id)

    @staticmethod
    def _tensor(output):  # noqa: ANN001,ANN205 - transformers returns a tensor or a model output
        return output if hasattr(output, "norm") else output.pooler_output

    def images(self, pictures: Sequence[PILImage]) -> np.ndarray:
        inputs = self.processor(images=list(pictures), return_tensors="pt").to(self.policy.torch_device)
        with self.policy.inference():
            features = self._tensor(self.model.get_image_features(**inputs))
        features = features / features.norm(dim=-1, keepdim=True)
        return features.float().cpu().numpy().astype(np.float32)

    def text(self, query: str) -> np.ndarray:
        inputs = self.processor(text=[query], return_tensors="pt", padding=True).to(self.policy.torch_device)
        with self.policy.inference():
            features = self._tensor(self.model.get_text_features(**inputs))
        features = features / features.norm(dim=-1, keepdim=True)
        return features.float().cpu().numpy().astype(np.float32)[0]


def embedder() -> Embedder:
    global _model
    with _lock:
        if _model is None:
            _model = Embedder()
        return _model


def embed_project(
    repo: ProjectRepository,
    *,
    batch: int = 16,
    progress: Callable[[float, str], None] | None = None,
    only_missing: bool = True,
) -> int:
    """Compute embeddings for a project's still images. Returns how many were added."""
    with connection() as conn:
        done = set(
            conn.execute(
                select(image_embedding.c.image_id).where(image_embedding.c.project_id == repo.project_id)
            ).scalars()
        )
    targets = [r for r in repo.images() if "#" not in r.path and (not only_missing or r.image_id not in done)]
    model = embedder()
    added = 0
    skipped = 0
    for start in range(0, len(targets), batch):
        opened: list[tuple[ImageRecord, PILImage]] = []
        for record in targets[start : start + batch]:
            try:
                with Image.open(local_path(record.path)) as handle:
                    opened.append((record, handle.convert("RGB")))
            except (OSError, ValueError):  # missing, truncated or not an image: the rest still get indexed
                logger.warning("Not embedding unreadable image %s", record.path)
                skipped += 1
        if not opened:
            continue
        chunk = [record for record, _ in opened]
        vectors = model.images([picture for _, picture in opened])
        with transaction() as conn:
            conn.execute(
                delete(image_embedding).where(image_embedding.c.image_id.in_([r.image_id for r in chunk]))
            )
            conn.execute(
                insert(image_embedding),
                [
                    {
                        "image_id": r.image_id,
                        "project_id": repo.project_id,
                        "model": MODEL,
                        "dim": int(v.shape[0]),
                        "vector": v.tobytes(),
                    }
                    for r, v in zip(chunk, vectors, strict=True)
                ],
            )
        added += len(chunk)
        if progress is not None:
            seen = added + skipped
            progress(
                min(100.0, seen / max(1, len(targets)) * 100), f"{seen}/{len(targets)}, {skipped} unreadable"
            )
    return added


def load_vectors(project_ids: Sequence[int]) -> tuple[list[tuple[int, int, str]], np.ndarray]:
    """``[(image_id, project_id, path)]`` and the matrix of their embeddings."""
    with connection() as conn:
        rows = conn.execute(
            select(
                image_embedding.c.image_id,
                image_embedding.c.project_id,
                image_embedding.c.vector,
                image.c.path,
            )
            .select_from(image_embedding.join(image, image.c.id == image_embedding.c.image_id))
            .where(image_embedding.c.project_id.in_(list(project_ids)))
            .order_by(image_embedding.c.image_id)
        ).all()
    if not rows:
        return [], np.zeros((0, 512), dtype=np.float32)
    meta = [(r.image_id, r.project_id, r.path) for r in rows]
    return meta, np.stack([np.frombuffer(r.vector, dtype=np.float32) for r in rows])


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
