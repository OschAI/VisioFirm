"""The images a similarity rule finds: those most like an example image, or a description of one."""

from __future__ import annotations

from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.filters import FilterRule
from visiofirm.services import similarity

DEFAULT_LIMIT = 1000


def similar_images(repo: ProjectRepository, rule: FilterRule) -> tuple[tuple[int, float], ...]:
    """Their ids and scores, the most alike first; none when nothing reaches the rule's ``min_score``."""
    meta, matrix = similarity.load_vectors([repo.project_id])
    if not meta:
        raise ValidationFailed("No embeddings yet: build the similarity index first")
    ids = [int(each[0]) for each in meta]
    example: int | None = None
    if rule.image is not None and rule.image.strip():
        record = repo.images.find(repo.images.path(rule.image))
        if record is None:
            raise ValidationFailed("Image not found in project", image=rule.image)
        example = record.image_id
        if example not in ids:
            raise ValidationFailed("That image has no embedding yet; rebuild the index", image=rule.image)
        query = matrix[ids.index(example)]
    elif rule.text is not None and rule.text.strip():
        query = similarity.embedder().text(rule.text.strip())
    else:
        raise ValidationFailed("A similarity rule needs image or text")
    floor = rule.min_score if rule.min_score is not None else 0.0
    # Its last digits depend on how many vectors there are: rounded, it is the same for the next page after a delete.
    scored = zip(ids, (round(float(score), 6) for score in matrix @ query), strict=True)
    ranked = sorted(
        (each for each in scored if each[0] != example and each[1] >= floor),
        key=lambda each: (-each[1], each[0]),
    )
    return tuple(ranked[: rule.limit or DEFAULT_LIMIT])
