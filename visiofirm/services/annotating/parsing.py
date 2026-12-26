"""What clients send as annotations, made ready to be stored."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from itertools import chain, islice
from typing import TypeVar

from visiofirm.annotypes import ProjectTask
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.errors import ValidationFailed
from visiofirm.schema.class_names import named
from visiofirm.schemas.annotations import AnnotationIn
from visiofirm.services import semantic
from visiofirm.services.annotation_checks import (
    check_required,
    validated,
)

K = TypeVar("K", str, int)


def parse_each(
    repo: ProjectRepository, sent: Mapping[K, Sequence[AnnotationIn]]
) -> dict[K, list[Annotation]]:
    """What clients sent for each of several images, checked at once: the project's classes are read once."""
    parsed = iter(parse(repo, [item for items in sent.values() for item in items]))
    return {place: list(islice(parsed, len(items))) for place, items in sent.items()}


def parse(repo: ProjectRepository, items: Iterable[AnnotationIn]) -> list[Annotation]:
    """What clients sent, each checked against its task's annotation type.

    An item answers the task it names, else the repository's task: the one
    the request is bound to, or the project's first. Bound to one task, an
    item naming another is refused. Attribute values and keypoint counts are
    checked against the class schema.
    """
    media = repo.setup_type.media
    home = repo.tasks.current()
    tasks = {t.key: t for t in repo.tasks.all()}
    schemas = repo.classes.schemas_by_task()
    names = repo.classes.names_by_task()
    parsed = []
    for item in items:
        task = home
        if item.task is not None and item.task != home.key:
            if repo.bound_task is not None or item.task not in tasks:
                raise ValidationFailed("Not a task of this request", task=item.task, tasks=sorted(tasks))
            task = tasks[item.task]
        annotation = item.to_domain(task, media)
        annotation = replace(annotation, label=named(annotation.label, names.get(task.task_id, ())))
        if item.track_id is not None and media != "video":
            raise ValidationFailed("track_id is only for video frames", track_id=item.track_id)
        if task.type_key == "text_region":
            annotation = _with_defaults(annotation, item, task)
        parsed.append(validated(annotation, schemas, task.task_id, media=media))
    return parsed


def _with_defaults(annotation: Annotation, item: AnnotationIn, task: ProjectTask) -> Annotation:
    """A text region that says of its text what its task's options say, where the client did not."""
    from visiofirm.annotypes.ocr import default_meta

    said = item.text_meta.model_fields_set if item.text_meta is not None else set()
    defaults = default_meta(task.config)
    of_task = {
        key: defaults[key]
        for key in ("language", "script", "legibility", "granularity")
        if key not in said and defaults.get(key) is not None
    }
    meta = {**(annotation.meta or defaults), **of_task}
    return replace(annotation, text_meta=json.dumps(meta, sort_keys=True))


def _settled(repo: ProjectRepository, image_id: int, annotations: Sequence[Annotation]) -> list[Annotation]:
    """An image's masks as one per class, none overlapping; every other kind as it is."""
    masks = [a for a in annotations if a.kind is AnnotationKind.MASK]
    if not masks:
        return list(annotations)
    record = repo.images.get(image_id)
    others = [a for a in annotations if a.kind is not AnnotationKind.MASK]
    return [*others, *semantic.disjoint(masks, record.height, record.width)]


def prepared(
    repo: ProjectRepository, image_id: int, annotations: Sequence[Annotation], *, reviewed: bool = False
) -> list[Annotation]:
    """An image's annotations checked and as they will be stored; ``reviewed``, they are to be complete.

    This is the slow half of a save, pixel work for a label map. It writes
    nothing, so a caller that opens a transaction does it before.
    """
    return prepared_each(repo, {image_id: annotations}, reviewed=reviewed)[image_id]


def prepared_each(
    repo: ProjectRepository, sent: Mapping[int, Sequence[Annotation]], *, reviewed: bool = False
) -> dict[int, list[Annotation]]:
    """:func:`prepared` for several images."""
    ready = {image_id: _settled(repo, image_id, annotations) for image_id, annotations in sent.items()}
    if reviewed:
        check_required(repo, [*chain.from_iterable(ready.values())])
    return ready


def as_proposals(annotations: Iterable[Annotation]) -> list[Annotation]:
    """Annotations as predictions, certain where they do not say how sure they are."""
    return [a if a.confidence is not None else replace(a, confidence=1.0) for a in annotations]
