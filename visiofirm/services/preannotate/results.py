"""A model's answers as annotations of the task's kind."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import replace

from visiofirm.annotypes.coordinates import points_of
from visiofirm.core.fields import ClassSchema, dump_values, load_values, reconcile_values
from visiofirm.domain import Annotation, AnnotationKind
from visiofirm.inference.detection import Found
from visiofirm.inference.semantic import ClassMap
from visiofirm.services import semantic
from visiofirm.services.outlines import mask_to_polygon
from visiofirm.services.preannotate.prompting import Prompting

# A joint at least this sure is visible; one less sure than the other is not there.
_VISIBLE = 0.5
_THERE = 0.05


def from_objects(found: Sequence[Found], kind: AnnotationKind) -> list[Annotation]:
    """One annotation per object that has what the task stores; a label map's have one per class."""
    if kind is AnnotationKind.MASK:
        drawn = [(one, one.mask) for one in found if one.mask is not None]
        return semantic.from_instances(
            [mask for _, mask in drawn], [one.label for one, _ in drawn], [one.score for one, _ in drawn]
        )
    made = (_from_object(one, kind) for one in found)
    return [annotation for annotation in made if annotation is not None]


def _from_object(one: Found, kind: AnnotationKind) -> Annotation | None:
    if kind is AnnotationKind.POLYGON:
        polygon = None if one.mask is None else mask_to_polygon(one.mask)
        if polygon is None:
            return None
        return Annotation(one.label, kind, polygon=polygon, confidence=one.score)
    if kind is AnnotationKind.KEYPOINTS:
        return _pose(one)
    # Only oriented models have an angle; the box of another is level.
    level = (one.box, 0.0)
    box, rotation = (one.turned or level) if kind is AnnotationKind.OBBOX else level
    return Annotation(one.label, kind, box=box, rotation=rotation, confidence=one.score)


def _pose(one: Found) -> Annotation | None:
    points = [(x, y, 2 if sure >= _VISIBLE else 1 if sure > _THERE else 0) for x, y, sure in one.joints]
    if not any(shown for _, _, shown in points):
        return None
    geometry = json.dumps({"points": points, "bbox": one.box.xywh}, separators=(",", ":"))
    return Annotation(
        one.label, AnnotationKind.KEYPOINTS, box=one.box, geometry=geometry, confidence=one.score
    )


def from_class_map(found: ClassMap, plan: Prompting) -> list[Annotation]:
    """A semantic model's classes, named as the project names them.

    A model class matches a class (or its ``prompt_map`` phrase) of the same
    name; ADE20K names several classes at once ("person;individual"), and any
    of them will do.
    """

    def project_label(name: str) -> str | None:
        aliases = (alias.strip().lower() for alias in re.split(r"[;,]", name))
        return next((plan.to_class[a] for a in aliases if a in plan.to_class), None)

    return semantic.from_class_map(found.classes, found.names, found.scores, project_label)


def fitting_schema(found: Sequence[Annotation], schemas: Mapping[str, ClassSchema]) -> list[Annotation]:
    """Keep predictions that fit their class: matching skeleton count, valid defaults."""
    kept: list[Annotation] = []
    for annotation in found:
        schema = schemas.get(annotation.label)
        if (
            annotation.kind is AnnotationKind.KEYPOINTS
            and schema is not None
            and schema.skeleton is not None
            and len(points_of(annotation)) != len(schema.skeleton.points)
        ):
            continue
        defs = schema.attributes if schema is not None else ()
        values = reconcile_values(defs, load_values(annotation.attributes))
        kept.append(replace(annotation, attributes=dump_values(values)))
    return kept
