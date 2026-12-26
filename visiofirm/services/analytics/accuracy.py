"""How closely each person's submitted passes match other people's on the same images."""

from __future__ import annotations

from collections import defaultdict
from itertools import combinations
from statistics import fmean

from visiofirm.annotypes.agreement import f1
from visiofirm.core.days import Period
from visiofirm.db.annotation_sets import Pass
from visiofirm.db.repository import ProjectRepository


def accuracy_by_person(repo: ProjectRepository, period: Period) -> dict[int, float]:
    """The mean F1 of the passes that each person submitted in the period with each other pass on their images."""
    of_image: defaultdict[int, list[Pass]] = defaultdict(list)
    for found in repo.sets.passes_beside(period):
        of_image[found.image_id].append(found)
    compared = {image_id: passes for image_id, passes in of_image.items() if len(passes) > 1}
    if not compared:
        return {}
    objects = repo.sets.submitted_objects(compared)
    scores: defaultdict[int, list[float]] = defaultdict(list)
    for image_id, passes in compared.items():
        drawn = objects.get(image_id, {})
        for one, other in combinations(passes, 2):
            alike = f1(drawn.get(one.set_id, []), drawn.get(other.set_id, []))
            for found in (one, other):
                if found.in_period:
                    scores[found.owner_id].append(alike)
    return {person: round(fmean(values), 4) for person, values in scores.items()}
