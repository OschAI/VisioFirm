"""Interoperability formats registered through the annotation-type registry.

Each module writes and reads one third-party dataset format:

* :mod:`~visiofirm.utils.formats.cvat` -- CVAT XML 1.1, images and video tracks,
  with attributes, skeletons and mutable per-frame attributes;
* :mod:`~visiofirm.utils.formats.labelstudio` -- Label Studio JSON, keeping
  predictions as predictions;
* :mod:`~visiofirm.utils.formats.labelme` -- LabelMe JSON;
* :mod:`~visiofirm.utils.formats.dota` -- DOTA, for oriented bounding boxes.

The annotation types in :mod:`visiofirm.annotypes` list these formats in their
``exporters`` and ``importers`` mappings; the registry, the API, the export
dialog and the importers all read that list. Import format detection lives
here too so the import service can route each file by its content rather than
by its extension alone (a ``.json`` may be COCO, Label Studio or LabelMe).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from io import BytesIO
from typing import TYPE_CHECKING, Any

from visiofirm.annotypes.base import ExportJob, TaskExporter
from visiofirm.domain import Media

if TYPE_CHECKING:  # pragma: no cover - typing only
    from visiofirm.domain import Annotation
    from visiofirm.fields import ClassSchema

IMAGE: frozenset[Media] = frozenset({"image"})
IMAGE_VIDEO: frozenset[Media] = frozenset({"image", "video"})

CVAT_XML = "CVAT_XML"
LABEL_STUDIO = "LABEL_STUDIO"
LABELME = "LABELME"
DOTA = "DOTA"

# Format key -> (module, image writer, video writer or None).
_WRITERS: dict[str, tuple[str, str, str | None]] = {
    CVAT_XML: ("visiofirm.utils.formats.cvat", "generate_cvat_xml_export", "generate_cvat_video_export"),
    LABEL_STUDIO: ("visiofirm.utils.formats.labelstudio", "generate_label_studio_export", None),
    LABELME: ("visiofirm.utils.formats.labelme", "generate_labelme_export", None),
    DOTA: ("visiofirm.utils.formats.dota", "generate_dota_export", None),
}


def format_exporter(name: str) -> TaskExporter:
    """A registry ``TaskExporter`` for one of the formats named above."""
    module_name, image_writer, video_writer = _WRITERS[name]
    media = IMAGE_VIDEO if video_writer is not None else IMAGE

    def write(job: ExportJob) -> BytesIO:
        from importlib import import_module

        module = import_module(module_name)
        if job.videos is not None and video_writer is not None:
            from visiofirm.utils.video_export_utils import ExportOptions

            options = ExportOptions(job.extract_frames, job.semantic)
            found: Any = getattr(module, video_writer)
            return found(job.repo, list(job.videos), options)  # type: ignore[no-any-return]
        found = getattr(module, image_writer)
        return found(job.repo, dict(job.splits or {}))  # type: ignore[no-any-return]

    return TaskExporter(media=media, write=write)


# --------------------------------------------------------------- detection
def detect_json_format(document: object) -> str | None:
    """Which JSON format ``document`` is, or ``None`` when it is not one of ours.

    COCO is the fallback (its parser reports malformed files itself), so this
    only recognises Label Studio and LabelMe positively.
    """
    if isinstance(document, list):
        if any(_looks_like_label_studio_task(item) for item in document):
            return LABEL_STUDIO
        return None
    if isinstance(document, dict):
        if _looks_like_label_studio_task(document):
            return LABEL_STUDIO
        if isinstance(document.get("shapes"), list) and any(
            key in document for key in ("imagePath", "imageData", "imageHeight", "imageWidth")
        ):
            return LABELME
    return None


def _looks_like_label_studio_task(item: object) -> bool:
    if not isinstance(item, dict):
        return False
    if not isinstance(item.get("data"), dict):
        return False
    if isinstance(item.get("annotations"), list) or isinstance(item.get("predictions"), list):
        return True
    return isinstance(item.get("result"), list)


def looks_like_dota_line(line: str) -> bool:
    """A DOTA row: eight coordinates, a class name, then a difficult flag."""
    parts = line.split()
    if len(parts) != 10:
        return False
    try:
        for token in parts[:8]:
            float(token)
    except ValueError:
        return False
    return True


# -------------------------------------------------------------- shared helpers
def attr_text(value: object) -> str:
    """An attribute value written to a text-based format.

    Booleans read as ``True``/``False`` (CVAT's spelling), lists as JSON and
    everything else as its string form. :func:`attr_from_text` reverses it.
    """
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (list, tuple)):
        return json.dumps(list(value))
    return str(value)


def attr_from_text(defn: Any, text: str | None) -> object:
    """Parse an attribute's text back to the field engine's type.

    ``defn`` is an :class:`~visiofirm.fields.AttributeDef`; a value that does
    not fit returns its raw text, which ``reconcile_values`` then drops.
    """
    if text is None:
        return None
    kind = defn.type
    if kind in ("bool", "boolean"):
        lowered = text.strip().lower()
        return lowered in ("true", "1", "yes", "on")
    if kind in ("number", "count", "rating"):
        try:
            value = float(text)
        except ValueError:
            return text
        if kind in ("count", "rating") or value.is_integer():
            return int(value)
        return value
    if kind == "multi":
        stripped = text.strip()
        if stripped.startswith("["):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    return parsed
            except json.JSONDecodeError:
                pass
        return [part.strip() for part in text.split(",") if part.strip()]
    return text


def parse_attributes(element: Any, schema: ClassSchema | None) -> dict[str, object]:
    """Read ``<attribute name="...">value</attribute>`` children of a CVAT shape."""
    by_key = {defn.key: defn for defn in (schema.attributes if schema is not None else ())}
    values: dict[str, object] = {}
    for child in element:
        if child.tag != "attribute":
            continue
        name = child.get("name")
        if not name or name not in by_key:
            continue
        values[name] = attr_from_text(by_key[name], child.text or "")
    return values


def apply_attributes(
    annotation: Annotation,
    raw: object,
    schema: ClassSchema | None,
    left_out: dict[str, int] | None = None,
) -> Annotation:
    """Attach the attribute values a file carries, keeping valid ones and filling defaults.

    ``left_out`` counts the values that cannot be stored, for the person who imports.
    """
    from dataclasses import replace

    from visiofirm.domain import AnnotationKind
    from visiofirm.fields import dump_values, json_fault, reconcile_values

    defs = schema.attributes if schema is not None else ()
    raw_values = raw if isinstance(raw, Mapping) else {}
    values = reconcile_values(defs, raw_values)  # type: ignore[arg-type]
    if left_out is not None:
        for defn in defs:
            if fault := json_fault(raw_values.get(defn.key)):
                reason = f"attribute {defn.key!r} {fault}"
                left_out[reason] = left_out.get(reason, 0) + 1
    updated = replace(annotation, attributes=dump_values(values))
    if updated.kind is AnnotationKind.KEYPOINTS:
        from visiofirm.annotypes.keypoints import validate_skeleton

        validate_skeleton(updated, schema.skeleton if schema is not None else None)
    return updated


def obb_from_corners(flat: list[float]) -> tuple[tuple[float, float, float, float], float]:
    """Four corners (flat x,y pairs) to ``(x, y, w, h)`` plus rotation about the centre.

    The inverse of the exporters' ``rotated_corners``: the extents of the
    turned corners would grow the object on every round trip.
    """
    xs, ys = flat[0::2], flat[1::2]
    sides = [math.hypot(xs[(i + 1) % 4] - xs[i], ys[(i + 1) % 4] - ys[i]) for i in range(4)]
    along, across = (sides[0] + sides[2]) / 2, (sides[1] + sides[3]) / 2
    rotation = math.degrees(math.atan2(ys[1] - ys[0], xs[1] - xs[0]))
    return (
        (sum(xs) / 4 - along / 2, sum(ys) / 4 - across / 2, max(along, 1e-3), max(across, 1e-3)),
        rotation,
    )


__all__ = [
    "CVAT_XML",
    "DOTA",
    "IMAGE",
    "IMAGE_VIDEO",
    "LABELME",
    "LABEL_STUDIO",
    "apply_attributes",
    "attr_from_text",
    "attr_text",
    "detect_json_format",
    "format_exporter",
    "looks_like_dota_line",
    "obb_from_corners",
]
