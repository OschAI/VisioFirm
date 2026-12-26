"""What an export reads: the project as it is today, or as a commit has it. Provisional, as all of the plugin API.

A version of a project gives these and nothing else, so an exporter cannot read today's labels from it by
accident. What no version holds is asked of :attr:`ExportSource.live`, where one sees that it is today's.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Protocol

from visiofirm.annotypes.task import ProjectTask
from visiofirm.core.fields import ClassSchema
from visiofirm.domain import Annotation, ImageRecord, SetupType

if TYPE_CHECKING:
    from visiofirm.db.projects import ProjectDetails
    from visiofirm.db.repository import ProjectRepository


class TaskSource(Protocol):
    def all(self, *, archived: bool = False) -> list[ProjectTask]: ...

    def named(self, key: str) -> ProjectTask: ...

    def current(self) -> ProjectTask:
        """The task the source is bound to, else the first."""
        ...


class ClassSource(Protocol):
    """The classes of the current task, in the order that numbers them."""

    def names_by_task(self) -> dict[int, list[str]]: ...

    def schemas(self) -> dict[str, ClassSchema]: ...

    def schemas_by_task(self) -> dict[int, dict[str, ClassSchema]]: ...


class ImageSource(Protocol):
    def all(self) -> list[ImageRecord]: ...

    def by_path(self) -> dict[str, ImageRecord]: ...

    def annotated(self) -> list[ImageRecord]:
        """Those with an object of a person, of the bound task if there is one."""
        ...

    def finished_empty(self) -> list[ImageRecord]:
        """Those that a person approved, or that are done, with nothing on them in any task; none of a version."""
        ...

    def splits(self) -> dict[str, str]:
        """The split of each image that has one, by its path."""
        ...

    def deleted(self) -> list[str]:
        """Names of images that have objects here and are no longer in the project."""
        ...


class AnnotationSource(Protocol):
    """Objects of the bound task, else of every task; ``predictions`` as in ``repo.annotations``."""

    def by_image(
        self, image_ids: Sequence[int] | None = None, *, predictions: bool | None = False
    ) -> dict[int, list[Annotation]]: ...


class ExportSource(Protocol):
    """A project, or a version of it."""

    @property
    def project(self) -> ProjectDetails:
        """Its name and description, which are today's."""
        ...

    @property
    def setup_type(self) -> SetupType:
        """What the project was made for, which never changes."""
        ...

    @property
    def tasks(self) -> TaskSource: ...

    @property
    def classes(self) -> ClassSource: ...

    @property
    def images(self) -> ImageSource: ...

    @property
    def annotations(self) -> AnnotationSource: ...

    @property
    def live(self) -> ProjectRepository:
        """The project of today, for what no version holds: its files, videos, fields, columns and metadata."""
        ...

    def is_version(self) -> bool:
        """Whether this is the project as an earlier commit has it."""
        ...

    def for_task(self, task: ProjectTask | str) -> ExportSource:
        """The same bound to one task, by record or key."""
        ...
