"""What an annotation has to meet before it is stored: its class, its values, and what an approval needs."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import replace
from itertools import chain

from visiofirm.core.fields import (
    ClassSchema,
    clean_value,
    dump_values,
    load_values,
    missing_required,
    normalize_values,
    reconcile_values,
)
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation, AnnotationHead, AnnotationKind
from visiofirm.errors import NotFound, UnfitName, ValidationFailed
from visiofirm.schema.class_names import fault_of

# What an object of a text task is called when it has none of the task's optional classes.
TEXT = "text"


def validated(
    annotation: Annotation,
    schemas: dict[int, dict[str, ClassSchema]],
    task_id: int,
    *,
    media: str = "image",
    reconcile: bool = False,
) -> Annotation:
    """Check an annotation's attribute values against its class schema.

    ``reconcile`` keeps the values that still fit and drops the rest, for
    stored values carried across a class's schema change or a relabel.
    In a video, a frame annotation stores only its frame-scoped values; any
    track-scoped values a client sent stay on the annotation until the save
    moves them to its track (``services.video_tracks``), without pulling in
    track-scoped defaults.
    """
    from visiofirm.annotypes.keypoints import validate_skeleton

    schema = schemas.get(task_id, {}).get(annotation.label)
    attributes = schema.attributes if schema is not None else ()
    stored = load_values(annotation.attributes)
    if media == "video" and attributes:
        by_key = {defn.key: defn for defn in attributes}
        unknown = sorted(set(stored) - set(by_key))
        if unknown and not reconcile:
            raise ValidationFailed("Unknown attribute", attribute=unknown[0], known=sorted(by_key))
        frame_defs = [defn for defn in attributes if defn.scope != "track"]
        track_defs = [defn for defn in attributes if defn.scope == "track"]
        known_values = {key: value for key, value in stored.items() if key in by_key}
        frame_raw = {key: value for key, value in known_values.items() if by_key[key].scope != "track"}
        track_raw = {key: value for key, value in known_values.items() if by_key[key].scope == "track"}
        if reconcile:
            values = reconcile_values(frame_defs, frame_raw)
            for key, raw in track_raw.items():
                try:
                    values[key] = clean_value(by_key[key], raw)
                except ValueError:
                    continue
        else:
            values = normalize_values(frame_defs, frame_raw)
            values.update(normalize_values(track_defs, track_raw, apply_defaults=False))
    else:
        values = reconcile_values(attributes, stored) if reconcile else normalize_values(attributes, stored)
    annotation = replace(annotation, attributes=dump_values(values), task_id=task_id)
    if annotation.kind is AnnotationKind.KEYPOINTS:
        validate_skeleton(annotation, schema.skeleton if schema is not None else None)
    return annotation


# What some images have already, asked for where something sent to them could not be stored if it were new.
There = Callable[[Collection[int]], Mapping[int, Sequence[Annotation]]]


def carried(repo: ProjectRepository, image_ids: Collection[int]) -> dict[int, list[Annotation]]:
    """What images have already: their annotations and proposals, and the objects of everybody's set of them."""
    found = repo.annotations.by_image(list(image_ids), predictions=None)
    for image_id, sets in repo.sets.objects_of_images(image_ids).items():
        found.setdefault(image_id, []).extend(chain.from_iterable(sets.values()))
    return found


def check_new(
    repo: ProjectRepository, sent: Mapping[int, Sequence[Annotation]], *, draft: bool, there: There
) -> None:
    """Refuse what may not be stored now on these images, though it stays where it is ``there`` already.

    That is so one object from an import or a model doesn't keep a person from saving the others. ``there``
    is read, and the project's classes are, while the images are held. A ``draft`` keeps the proposals sent
    with it proposals, whose class nobody has to have added.
    """
    check_whole(repo, sent, there=there)
    drawn = {i: [a for a in found if not (draft and a.is_prediction)] for i, found in sent.items()}
    check_classes(repo, drawn, there=there)


def check_whole(repo: ProjectRepository, sent: Mapping[int, Sequence[Annotation]], *, there: There) -> None:
    """Refuse an object without a class's name or with one that no class can have, and a polygon that encloses nothing."""
    odd = {image_id: found for image_id, found in sent.items() if any(map(_is_odd, found))}
    if not odd:
        return
    stored = there(odd)
    names = set(chain(*repo.classes.names_by_task().values()))
    for image_id, found in odd.items():
        _check_odd(found, stored.get(image_id, ()), names)


def _is_odd(annotation: Annotation) -> bool:
    flat = annotation.polygon is not None and annotation.polygon.is_flat
    return flat or not annotation.label or fault_of(annotation.label) is not None


def _check_odd(sent: Sequence[Annotation], stored: Sequence[Annotation], names: Collection[str]) -> None:
    unfit = {a.label for a in sent if a.label}.difference(names, (a.label for a in stored))
    if fault := next(filter(None, map(fault_of, sorted(unfit))), None):
        raise UnfitName(fault)
    if any(not a.label for a in sent) and all(a.label.strip() for a in stored):
        raise ValidationFailed("A class needs a name")
    stays = {a.polygon for a in stored}
    for annotation in sent:
        if (shape := annotation.polygon) is not None and shape.is_flat and shape not in stays:
            shape.enclosing(annotation.label)


def check_classes(
    repo: ProjectRepository, drawn: Mapping[int, Sequence[Annotation]], *, there: There
) -> None:
    """Refuse a person's objects whose class the task doesn't have, such as one deleted meanwhile.

    Held images make this sure: whoever deletes or renames a class waits for them.
    """
    if not any(drawn.values()):
        return
    names = repo.classes.names_by_task()
    home = repo.tasks.current().task_id
    without = {
        i: [a for a in found if a.label not in names.get(a.task_id or home, ())] for i, found in drawn.items()
    }
    unknown = _still_unknown(repo, {i: found for i, found in without.items() if found}, home, there)
    if unknown:
        if {a.task_id or home for a in unknown} - {task.task_id for task in repo.tasks.all(archived=True)}:
            raise NotFound("Task not found")  # it went with its classes
        first, *others = sorted({a.label for a in unknown})
        more = f" (and {len(others)} more)" if others else ""
        raise ValidationFailed(
            f"'{first}'{more} is not a class of this task: add it first", labels=[first, *others]
        )


def _still_unknown(
    repo: ProjectRepository, unknown: Mapping[int, Sequence[Annotation]], home: int, there: There
) -> list[Annotation]:
    """Those whose class is neither on their image already nor what an object of a text task is called."""
    if not unknown:
        return []
    stored = there(unknown)
    texts = {task.task_id for task in repo.tasks.all() if task.type_key == "text_region"}
    left = []
    for image_id, found in unknown.items():
        stays = {name for a in stored.get(image_id, ()) for name in (a.label, a.label.strip())}
        left += [
            a
            for a in found
            if a.label not in stays and not (a.label == TEXT and (a.task_id or home) in texts)
        ]
    return left


def check_required(repo: ProjectRepository, annotations: Sequence[Annotation | AnnotationHead]) -> None:
    """Refuse an approval that leaves a required attribute empty."""
    schemas = repo.classes.schemas_by_task()
    home = repo.tasks.current().task_id if any(a.task_id is None for a in annotations) else 0
    named = {a.track_id for a in annotations if a.track_id is not None}
    of_track = {i: load_values(track.attributes) for i, track in repo.tracks.those_there(named).items()}
    missing: list[tuple[str, list[str]]] = []
    for annotation in annotations:
        schema = schemas.get(annotation.task_id or home, {}).get(annotation.label)
        if schema is None or not schema.attributes:
            continue
        values = {**of_track.get(annotation.track_id or 0, {}), **load_values(annotation.attributes)}
        lacking = missing_required(schema.attributes, values)
        if lacking:
            missing.append((annotation.label, lacking))
    if missing:
        label, lacking = missing[0]
        raise ValidationFailed(
            f"Required attribute missing on {label}: {', '.join(lacking)}",
            missing=[{"label": name, "attributes": keys} for name, keys in missing],
        )


def check_relabel(repo: ProjectRepository, label: str, matching: Sequence[AnnotationHead]) -> None:
    classes = repo.classes.names()
    if label not in classes:
        raise ValidationFailed("Not a class of this project: add it first", label=label, classes=classes)
    tracked = sorted({a.track_id for a in matching if a.track_id is not None})
    if tracked:
        raise ValidationFailed(
            "Relabel a video track through PATCH /tracks/{id}, so every frame follows", track_ids=tracked
        )
