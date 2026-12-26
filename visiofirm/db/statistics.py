"""How far along a project is: its images, those done, and what is on them."""

from __future__ import annotations

from sqlalchemy import func, select

from visiofirm.db.engine import connection
from visiofirm.db.records import ProjectStatistics, ProjectTotals
from visiofirm.db.scope import ProjectScope
from visiofirm.db.tables import annotation, image


class Statistics:
    """Counts of a whole project, whatever task is bound."""

    def __init__(self, scope: ProjectScope) -> None:
        self._scope = scope

    def totals(self) -> ProjectTotals:
        """In one query: what a list of projects shows of each."""
        human = (
            select(annotation.c.id)
            .where(annotation.c.image_id == image.c.id, annotation.c.confidence.is_(None))
            .exists()
        )
        with connection() as conn:
            row = conn.execute(
                select(func.count(), func.count().filter(human), func.count(image.c.reviewed_at)).where(
                    image.c.project_id == self._scope.project_id
                )
            ).one()
        return ProjectTotals(*row)

    def summary(self) -> ProjectStatistics:
        """The totals, how many objects each class has, and how many each image."""
        totals = self.totals()
        human = annotation.c.confidence.is_(None)
        by_class = (
            select(annotation.c.label, func.count().label("n"))
            .where(human, annotation.c.image_id.in_(self._scope.owned_image_ids()))
            .group_by(annotation.c.label)
            .order_by(func.count().desc(), annotation.c.label)
        )
        by_image = (
            select(func.count(annotation.c.id))
            .select_from(image.outerjoin(annotation, (annotation.c.image_id == image.c.id) & human))
            .where(image.c.project_id == self._scope.project_id)
            .group_by(image.c.id)
            .order_by(image.c.id)
        )
        with connection() as conn:
            distribution = {label: number for label, number in conn.execute(by_class)}
            per_image = list(conn.execute(by_image).scalars())
        return ProjectStatistics(totals.images, totals.annotated, totals.reviewed, distribution, per_image)
