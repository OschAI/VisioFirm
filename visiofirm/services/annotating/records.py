"""What is told of a change: the log of saves, and a summary of its objects."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationHead


@dataclass(frozen=True, slots=True)
class Summary:
    """The objects of a change, counted by class, and the names of their images."""

    by_class: dict[str, int]
    images: list[str]


def summed_up(repo: ProjectRepository, items: Sequence[AnnotationHead]) -> Summary:
    names = repo.images.filenames({a.image_id for a in items})
    return Summary(dict(Counter(a.label for a in items)), sorted(names.values()))


def log_edit(repo: ProjectRepository, changed: Iterable[Annotation | AnnotationHead]) -> None:
    """Log an edit of some objects; a proposal is no one's annotation yet."""
    repo.saves.record_many((a.image_id for a in changed if not a.is_prediction), "edited")
