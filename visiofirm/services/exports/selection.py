"""Which images an export has, and how many of them are annotated."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path

from visiofirm.annotypes import ExportSource
from visiofirm.db.engine import at_one_moment, connection
from visiofirm.db.item_meta import has_item_data
from visiofirm.db.repository import ProjectRepository
from visiofirm.errors import ValidationFailed
from visiofirm.schemas.exports import ExportContents, ExportScope
from visiofirm.services.exports.table import UNIFIED_FORMATS
from visiofirm.services.versions.snapshots import source_at


@dataclass(frozen=True, slots=True)
class Selection:
    """Paths of the images an export is of, each list in the order they were added."""

    annotated: list[str]
    empty: list[str]
    unannotated: list[str]
    with_unannotated: bool

    @property
    def paths(self) -> list[str]:
        return [*self.annotated, *self.empty, *(self.unannotated if self.with_unannotated else ())]

    def contents(self, *, gone: Collection[str] = ()) -> ExportContents:
        """What the archive holds, without the files ``gone``, given by their names."""

        def there(paths: Iterable[str]) -> int:
            return sum(Path(path).name not in gone for path in paths)

        annotated, empty = there(self.annotated), there(self.empty)
        unannotated = there(self.unannotated) if self.with_unannotated else 0
        return ExportContents(
            images=annotated + empty + unannotated,
            annotated=annotated,
            empty=empty,
            unannotated=unannotated,
            left_out=0 if self.with_unannotated else len(self.unannotated),
        )


@at_one_moment()
def select_images(
    source: ExportSource,
    format: str | None,
    images: Collection[str] | None,
    *,
    tasks: Collection[str] | None,
    unannotated: bool,
) -> Selection:
    """The images of ``images``, by name, or of the whole project.

    Of an export of some ``tasks``, by key, an image that only another one annotated is not annotated: nobody
    said that these have nothing on it.

    Fields, columns and metadata are of images whether annotated or not, so the formats of every task have all
    images of a project with any. A version holds none, and does not say which images it left without annotations.
    """
    if unannotated and source.is_version():
        raise ValidationFailed("A version does not say which images were not annotated: export without them")
    every = source.images.all()
    if images:
        wanted = {Path(name).name for name in images}
        every = [record for record in every if Path(record.path).name in wanted]
    exported = [source.for_task(key) for key in tasks] if tasks else [source]
    annotated = {record.image_id for of_task in exported for record in of_task.images.annotated()}
    empty = {record.image_id for record in source.images.finished_empty()}
    rest = [record for record in every if record.image_id not in annotated]
    return Selection(
        annotated=[record.path for record in every if record.image_id in annotated],
        empty=[record.path for record in rest if record.image_id in empty],
        unannotated=[record.path for record in rest if record.image_id not in empty],
        with_unannotated=unannotated or (format in UNIFIED_FORMATS and _has_item_data(source)),
    )


def _has_item_data(source: ExportSource) -> bool:
    if source.is_version():
        return False
    with connection() as conn:
        return has_item_data(conn, source.live.project_id)


def contents_of(repo: ProjectRepository, scope: ExportScope) -> ExportContents:
    """What an export of these images would hold, if none of their files is gone."""
    if repo.setup_type.is_video:
        raise ValidationFailed("Only an export of images can say how many of them it holds")
    source = source_at(repo, scope.ref)
    found = select_images(
        source, scope.format, scope.images, tasks=scope.tasks, unannotated=scope.unannotated
    )
    return found.contents()
