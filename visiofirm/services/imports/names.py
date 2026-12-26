"""Which of a project's classes a dataset's class is."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from rapidfuzz.distance import Levenshtein

from visiofirm.inference.class_names import assign, same_name, synonym


class NameMatcher:
    """Which of the project's classes a dataset's class is: by name, COCO or VOC synonym, or near spelling."""

    def __init__(self, project_classes: Iterable[str], similarity_threshold: float = 0.85) -> None:
        self.project_classes = [cls.strip() for cls in project_classes if cls.strip()]
        self.similarity_threshold = similarity_threshold
        self._assigned: dict[str, str] | None = None

    def among(self, names: Iterable[object]) -> NameMatcher:
        """This matcher for a file with these class names, no two of which become one class.

        A name that is only like a class's gives way to the one that is the class's own.
        """
        bound = NameMatcher(self.project_classes, self.similarity_threshold)
        bound._assigned = assign(
            (name.strip() for name in names if isinstance(name, str)),
            self.project_classes,
            (synonym, self._similar),
        )
        return bound

    def match(self, annotation_class: str | None) -> str | None:
        name = (annotation_class or "").strip()
        if not name:
            return None
        if self._assigned is not None:
            return self._assigned.get(name) or same_name(name, self.project_classes)
        return assign([name], self.project_classes, (synonym, self._similar)).get(name)

    def _similar(self, name: str, classes: Sequence[str]) -> str | None:
        best, best_similarity = None, 0.0
        for candidate in classes:
            distance = Levenshtein.distance(name.lower(), candidate.lower())
            similarity = 1.0 - distance / max(len(name), len(candidate))
            if similarity > best_similarity and similarity >= self.similarity_threshold:
                best, best_similarity = candidate, similarity
        return best
