"""What a model makes of each image as one vector, by which images are compared."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass

from sqlalchemy import delete, insert, select

from visiofirm.db.engine import among, connection, transaction
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import image, image_embedding

SIZE_OF_NUMBER = 4  # bytes: a vector is stored as float32


@dataclass(frozen=True, slots=True)
class Embedded:
    """An image and its vector."""

    image_id: int
    project_id: int
    path: str
    vector: bytes


class Embeddings:
    """The vectors of a project's images."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    def image_ids(self) -> set[int]:
        """The images that have one."""
        mine = image_embedding.c.project_id == self._scope.project_id
        with connection() as conn:
            return set(conn.execute(select(image_embedding.c.image_id).where(mine)).scalars())

    def put(self, vectors: Mapping[int, bytes], *, model: str) -> None:
        """Replace those of these images; of one that was deleted meanwhile nothing is stored."""
        with self._scope.holding(vectors) as there, transaction() as conn:
            conn.execute(delete(image_embedding).where(among(image_embedding.c.image_id, list(vectors))))
            rows = [
                {
                    "image_id": image_id,
                    "project_id": self._scope.project_id,
                    "model": model,
                    "dim": len(vector) // SIZE_OF_NUMBER,
                    "vector": vector,
                }
                for image_id, vector in vectors.items()
                if image_id in there
            ]
            if rows:
                conn.execute(insert(image_embedding), rows)


def of_projects(project_ids: Collection[int]) -> list[Embedded]:
    """Every image of these projects that has a vector, in the order they were added."""
    chosen = (
        select(
            image_embedding.c.image_id,
            image_embedding.c.project_id,
            image_embedding.c.vector,
            image.c.path,
        )
        .select_from(image_embedding.join(image, image.c.id == image_embedding.c.image_id))
        .where(among(image_embedding.c.project_id, project_ids))
        .order_by(image_embedding.c.image_id)
    )
    with connection() as conn:
        return [Embedded(row.image_id, row.project_id, row.path, row.vector) for row in conn.execute(chosen)]
