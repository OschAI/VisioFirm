"""A project as a commit has it, for what reads an :class:`~visiofirm.annotypes.ExportSource`.

It is no repository, and its parts extend none: what a version does not hold is missing here, and is
never answered with today's.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from visiofirm.annotypes import ExportSource, ProjectTask
from visiofirm.core.versions import EMPTY, Content, to_annotations
from visiofirm.db.engine import (
    at_one_moment,
)
from visiofirm.db.projects import ProjectDetails
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, ImageRecord, SetupType
from visiofirm.errors import NotFound, ValidationFailed
from visiofirm.services.versions.contents import contents_of, image_key
from visiofirm.services.versions.reading import read
from visiofirm.services.versions.tasks import Schemas, VersionTasks, completed, tasks_now


def snapshot(repo: ProjectRepository, ref: str) -> Snapshot:
    """The whole project as a ref has it, whatever task ``repo`` is bound to."""
    with at_one_moment():
        found = read(repo, ref)
        blobs = contents_of(repo, found, only=found.images.values())
        today = tasks_now(repo, archived=True)
        held = found.tasks or tasks_now(repo)
    complete = completed(held, blobs.values(), [today])
    whole = ProjectRepository(repo.project_id, repo.root)
    return Snapshot(whole, ObjectsThen(found.images, blobs), complete)


def source_at(repo: ProjectRepository, ref: str | None) -> ExportSource:
    """What an export at ``ref`` reads: today's work without one, and for ``main``."""
    return snapshot(repo, ref) if ref and ref != "main" else repo


@dataclass(frozen=True, slots=True)
class TasksThen:
    """The tasks as a version has them."""

    held: VersionTasks
    live: ProjectRepository

    def all(self, *, archived: bool = False) -> list[ProjectTask]:
        return list(self.held.tasks)

    def named(self, key: str) -> ProjectTask:
        found = next((task for task in self.held.tasks if task.key == key), None)
        if found is None:
            raise NotFound("Task not found", task=key, tasks=[task.key for task in self.held.tasks])
        return found

    def current(self) -> ProjectTask:
        bound = self.live.bound_task
        if bound is None and not self.held.tasks:
            raise ValidationFailed("This version has no task", project=self.live.folder)
        return bound or self.held.tasks[0]


@dataclass(frozen=True, slots=True)
class ClassesThen:
    """The classes as a version has them."""

    held: VersionTasks
    tasks: TasksThen

    def names_by_task(self) -> dict[int, list[str]]:
        return {task_id: list(schemas) for task_id, schemas in self.held.classes.items()}

    def schemas(self) -> Schemas:
        return self.held.classes.get(self.tasks.current().task_id, {})

    def schemas_by_task(self) -> dict[int, Schemas]:
        return self.held.classes


@dataclass(frozen=True, slots=True)
class ObjectsThen:
    """What a version has on its images: ``manifest`` names it, ``contents`` holds it."""

    manifest: Mapping[str, str]
    contents: Mapping[str, Content]

    def on(self, name: str, task: ProjectTask | None) -> list[Annotation]:
        """The objects of one task, or of all, on the image with this name."""
        digest = self.manifest.get(name, EMPTY)
        if digest == EMPTY:
            return []
        found = to_annotations(self.contents[digest])
        return [a for a in found if task is None or a.task_id == task.task_id]

    def any_on(self, name: str, task: ProjectTask | None) -> bool:
        if task is None:  # no need to read them
            return self.manifest.get(name, EMPTY) != EMPTY
        return bool(self.on(name, task))

    def names(self) -> list[str]:
        return [name for name, digest in self.manifest.items() if digest != EMPTY]


@dataclass(frozen=True, slots=True)
class ImagesThen:
    """The images of today, which no version stores, with what this one has on them."""

    objects: ObjectsThen
    live: ProjectRepository

    def all(self) -> list[ImageRecord]:
        return self.live.images.all()

    def by_path(self) -> dict[str, ImageRecord]:
        return self.live.images.by_path()

    def annotated(self) -> list[ImageRecord]:
        task = self.live.bound_task
        return [record for record in self.all() if self.objects.any_on(image_key(record.path), task)]

    def finished_empty(self) -> list[ImageRecord]:
        """None: a version does not say which images were approved with nothing on them."""
        return []

    def splits(self) -> dict[str, str]:
        """None: which split an image is in is the project's of today, not the version's."""
        return {}

    def deleted(self) -> list[str]:
        present = {image_key(record.path) for record in self.all()}
        return sorted(name for name in self.objects.names() if name not in present)


@dataclass(frozen=True, slots=True)
class AnnotationsThen:
    """The objects of a version. It has no predictions."""

    objects: ObjectsThen
    images: ImagesThen

    def by_image(
        self, image_ids: Sequence[int] | None = None, *, predictions: bool | None = False
    ) -> dict[int, list[Annotation]]:
        if predictions is True:
            return {}
        wanted = set(image_ids) if image_ids is not None else None
        task = self.images.live.bound_task
        return {
            record.image_id: [replace(a, image_id=record.image_id) for a in found]
            for record in self.images.all()
            if wanted is None or record.image_id in wanted
            if (found := self.objects.on(image_key(record.path), task))
        }


class Snapshot:
    """A project as it was at a commit: an :class:`~visiofirm.annotypes.ExportSource`, as the live project is."""

    def __init__(self, live: ProjectRepository, objects: ObjectsThen, held: VersionTasks) -> None:
        self.live = live
        self._objects = objects
        self._held = held

    @property
    def project(self) -> ProjectDetails:
        return self.live.project

    @property
    def setup_type(self) -> SetupType:
        return self.live.setup_type

    @property
    def tasks(self) -> TasksThen:
        return TasksThen(self._held, self.live)

    @property
    def classes(self) -> ClassesThen:
        return ClassesThen(self._held, self.tasks)

    @property
    def images(self) -> ImagesThen:
        return ImagesThen(self._objects, self.live)

    @property
    def annotations(self) -> AnnotationsThen:
        return AnnotationsThen(self._objects, self.images)

    def is_version(self) -> bool:
        return True

    def for_task(self, task: ProjectTask | str) -> Snapshot:
        chosen = self.tasks.named(task) if isinstance(task, str) else task
        return Snapshot(self.live.for_task(chosen), self._objects, self._held)
