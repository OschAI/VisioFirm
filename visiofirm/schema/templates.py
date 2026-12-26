"""Built-in ``project.json`` templates: five complete starting points.

Each is just a :class:`ProjectSchemaDocument`: tasks with classes and
attributes, item fields and custom columns. ``Count events in a video`` is the
pack-picks worked example (events with fields, a derived count, metadata-backed
device field and two editor columns).
"""

from __future__ import annotations

from dataclasses import dataclass

from visiofirm.core.skeletons import COCO17
from visiofirm.domain import Media
from visiofirm.schema.document import ProjectSchemaDocument


@dataclass(frozen=True, slots=True)
class BuiltinTemplate:
    key: str
    name: str
    description: str
    media: Media
    document: ProjectSchemaDocument


def _doc(raw: dict[str, object]) -> ProjectSchemaDocument:
    return ProjectSchemaDocument.model_validate(raw)


DRIVING_SCENES = BuiltinTemplate(
    key="driving_scenes",
    name="Driving scenes",
    description=(
        "Dashcam boxes with occluded and truncated attributes, time of day, road type and "
        "weather fields, and a Pedestrians column."
    ),
    media="image",
    document=_doc(
        {
            "media": "image",
            "tasks": [
                {
                    "key": "vehicles",
                    "name": "Vehicles",
                    "type": "box",
                    "classes": [
                        {
                            "name": "car",
                            "attributes": [
                                {"key": "occluded", "type": "bool", "hotkey": "1"},
                                {"key": "truncated", "type": "bool", "hotkey": "2"},
                            ],
                        },
                        {
                            "name": "truck",
                            "attributes": [
                                {"key": "occluded", "type": "bool", "hotkey": "1"},
                                {"key": "truncated", "type": "bool", "hotkey": "2"},
                            ],
                        },
                        {
                            "name": "bus",
                            "attributes": [
                                {"key": "occluded", "type": "bool", "hotkey": "1"},
                                {"key": "truncated", "type": "bool", "hotkey": "2"},
                            ],
                        },
                        {
                            "name": "person",
                            "attributes": [{"key": "occluded", "type": "bool", "hotkey": "1"}],
                        },
                    ],
                }
            ],
            "fields": [
                {
                    "key": "time_of_day",
                    "type": "choice",
                    "options": ["day", "dawn", "dusk", "night"],
                    "required": True,
                    "group": "Context",
                },
                {
                    "key": "road_type",
                    "type": "choice",
                    "options": ["urban", "highway", "rural"],
                    "group": "Context",
                },
                {
                    "key": "weather",
                    "type": "choice",
                    "options": ["clear", "overcast", "rain", "fog", "snow"],
                    "group": "Context",
                },
            ],
            "columns": [
                {
                    "key": "vehicles",
                    "name": "Vehicles",
                    "source": {"type": "count", "task": "vehicles"},
                    "format": "number",
                },
                {
                    "key": "pedestrians",
                    "name": "Pedestrians",
                    "source": {"type": "count", "task": "vehicles", "cls": "person"},
                    "format": "number",
                },
                {
                    "key": "time_of_day",
                    "name": "Time of day",
                    "source": {"type": "field", "field": "time_of_day"},
                    "format": "choice",
                    "show_in_editor": True,
                },
            ],
        }
    ),
)

RETAIL_SHELF_AUDIT = BuiltinTemplate(
    key="retail_shelf_audit",
    name="Retail shelf audit",
    description=(
        "Products as boxes (out-of-stock attribute), price tags as OCR text regions, store and "
        "aisle metadata columns, and Out-of-stock and Tags-read columns."
    ),
    media="image",
    document=_doc(
        {
            "media": "image",
            "tasks": [
                {
                    "key": "products",
                    "name": "Products",
                    "type": "box",
                    "classes": [
                        {
                            "name": "product",
                            "attributes": [{"key": "out_of_stock", "type": "bool", "hotkey": "1"}],
                        }
                    ],
                },
                {
                    "key": "price_tags",
                    "name": "Price tags",
                    "type": "text_region",
                    "config": {
                        "language": "en",
                        "script": "printed",
                        "legibility": "legible",
                        "granularity": "line",
                    },
                    "classes": [{"name": "price_tag"}],
                },
            ],
            "fields": [
                {"key": "notes", "type": "text", "group": "Audit"},
            ],
            "columns": [
                {
                    "key": "out_of_stock",
                    "name": "Out-of-stock",
                    "source": {
                        "type": "aggregate",
                        "task": "products",
                        "cls": "product",
                        "field": "out_of_stock",
                        "op": "ratio",
                    },
                    "format": "ratio",
                },
                {
                    "key": "tags_read",
                    "name": "Tags-read",
                    "source": {"type": "aggregate", "task": "price_tags", "op": "text_ratio"},
                    "format": "ratio",
                },
                {
                    "key": "store",
                    "name": "Store",
                    "source": {"type": "meta", "meta": "store"},
                    "format": "text",
                },
                {
                    "key": "aisle",
                    "name": "Aisle",
                    "source": {"type": "meta", "meta": "aisle"},
                    "format": "text",
                },
            ],
        }
    ),
)

MEDICAL_STUDY = BuiltinTemplate(
    key="medical_study",
    name="Medical study",
    description=(
        "Polygon lesions with a lesion-type attribute, modality, body part, study date and a "
        "reader confidence rating."
    ),
    media="image",
    document=_doc(
        {
            "media": "image",
            "tasks": [
                {
                    "key": "lesions",
                    "name": "Lesions",
                    "type": "polygon",
                    "classes": [
                        {
                            "name": "lesion",
                            "attributes": [
                                {
                                    "key": "lesion_type",
                                    "type": "choice",
                                    "options": ["benign", "suspicious", "malignant"],
                                    "required": True,
                                    "hotkey": "1",
                                }
                            ],
                        }
                    ],
                }
            ],
            "fields": [
                {
                    "key": "modality",
                    "type": "choice",
                    "options": ["CT", "MRI", "X-ray", "Ultrasound"],
                    "required": True,
                    "group": "Study",
                },
                {"key": "body_part", "type": "text", "required": True, "group": "Study"},
                {"key": "study_date", "type": "date", "required": True, "group": "Study"},
                {
                    "key": "reader_confidence",
                    "type": "rating",
                    "min": 1,
                    "max": 5,
                    "required": True,
                    "group": "Reader",
                },
            ],
            "columns": [
                {
                    "key": "lesions",
                    "name": "Lesions",
                    "source": {"type": "count", "task": "lesions"},
                    "format": "number",
                },
                {
                    "key": "reader_confidence",
                    "name": "Reader confidence",
                    "source": {"type": "field", "field": "reader_confidence"},
                    "format": "number",
                    "show_in_editor": True,
                },
                {
                    "key": "study_date",
                    "name": "Study date",
                    "source": {"type": "field", "field": "study_date"},
                    "format": "date",
                },
                {
                    "key": "modality",
                    "name": "Modality",
                    "source": {"type": "field", "field": "modality"},
                    "format": "choice",
                },
            ],
        }
    ),
)

STREET_MULTIMODAL = BuiltinTemplate(
    key="street_multimodal",
    name="Street multimodal",
    description="Vehicles, pose (COCO-17 keypoints), OCR signs and weather tasks in one image project.",
    media="image",
    document=_doc(
        {
            "media": "image",
            "tasks": [
                {
                    "key": "vehicles",
                    "name": "Vehicles",
                    "type": "box",
                    "classes": ["car", "truck", "bus", "motorcycle"],
                },
                {
                    "key": "pose",
                    "name": "Pose",
                    "type": "keypoints",
                    "classes": [
                        {
                            "name": "person",
                            "skeleton": COCO17.model_dump(mode="json", exclude_none=True),
                        }
                    ],
                },
                {
                    "key": "signs",
                    "name": "Signs",
                    "type": "text_region",
                    "config": {
                        "language": "en",
                        "script": "printed",
                        "legibility": "legible",
                        "granularity": "line",
                    },
                    "classes": [{"name": "sign"}],
                },
                {
                    "key": "weather",
                    "name": "Weather",
                    "type": "classification",
                    "classes": ["sunny", "overcast", "rain", "snow", "fog"],
                },
            ],
            "fields": [
                {
                    "key": "time_of_day",
                    "type": "choice",
                    "options": ["day", "dusk", "night"],
                    "group": "Context",
                },
                {"key": "visibility", "type": "rating", "min": 1, "max": 5, "group": "Quality"},
            ],
            "columns": [
                {
                    "key": "vehicles",
                    "name": "Vehicles",
                    "source": {"type": "count", "task": "vehicles"},
                    "format": "number",
                },
                {
                    "key": "pedestrians",
                    "name": "Pedestrians",
                    "source": {"type": "count", "task": "pose", "cls": "person"},
                    "format": "number",
                },
                {
                    "key": "signs_read",
                    "name": "Signs read",
                    "source": {"type": "aggregate", "task": "signs", "op": "text_ratio"},
                    "format": "ratio",
                },
                {
                    "key": "time_of_day",
                    "name": "Time of day",
                    "source": {"type": "field", "field": "time_of_day"},
                    "format": "choice",
                    "show_in_editor": True,
                },
            ],
        }
    ),
)

COUNT_VIDEO_EVENTS = BuiltinTemplate(
    key="count_video_events",
    name="Count events in a video",
    description=(
        "The pack-picks worked example: one video item per clip, an event task 'case_placed' with "
        "size and hand fields, a segment task 'hands_occluded', item fields (pick status P/X/N, "
        "cases placed derived with must_match, packs on screen, device from meta.device) and the "
        "Cases placed and Device columns shown in the editor."
    ),
    media="video",
    document=_doc(
        {
            "media": "video",
            "tasks": [
                {
                    "key": "case_placed",
                    "name": "Case placed",
                    "type": "event",
                    "classes": [
                        {
                            "name": "case_placed",
                            "attributes": [
                                {
                                    "key": "size",
                                    "type": "choice",
                                    "options": ["S", "M", "L"],
                                    "required": True,
                                    "hotkey": "1",
                                },
                                {
                                    "key": "hand",
                                    "type": "choice",
                                    "options": ["left", "right", "both"],
                                    "required": True,
                                    "hotkey": "2",
                                },
                            ],
                        }
                    ],
                },
                {
                    "key": "hands_occluded",
                    "name": "Hands occluded",
                    "type": "segment",
                    "classes": [{"name": "hands_occluded"}],
                },
            ],
            "fields": [
                {
                    "key": "pick_status",
                    "type": "choice",
                    "options": ["P", "X", "N"],
                    "required": True,
                    "hotkey": "1",
                    "group": "Answer",
                },
                {
                    "key": "cases_placed",
                    "type": "count",
                    "required": True,
                    "min": 0,
                    "derive": {"task": "case_placed", "mode": "must_match"},
                    "group": "Answer",
                },
                {
                    "key": "packs_on_screen",
                    "type": "number",
                    "required": True,
                    "min": 0,
                    "max": 50,
                    "group": "Answer",
                },
                {
                    "key": "device",
                    "type": "text",
                    "default_from": "meta.device",
                    "group": "Context",
                },
            ],
            "columns": [
                {
                    "key": "cases_placed",
                    "name": "Cases placed",
                    "source": {"type": "field", "field": "cases_placed"},
                    "format": "number",
                    "show_in_editor": True,
                },
                {
                    "key": "device",
                    "name": "Device",
                    "source": {"type": "field", "field": "device"},
                    "format": "text",
                    "show_in_editor": True,
                },
            ],
            "field_weights": {"pick_status": 2.0},
        }
    ),
)

BUILTIN_TEMPLATES: tuple[BuiltinTemplate, ...] = (
    DRIVING_SCENES,
    RETAIL_SHELF_AUDIT,
    MEDICAL_STUDY,
    STREET_MULTIMODAL,
    COUNT_VIDEO_EVENTS,
)
BUILTIN_BY_KEY = {template.key: template for template in BUILTIN_TEMPLATES}

__all__ = ["BUILTIN_BY_KEY", "BUILTIN_TEMPLATES", "BuiltinTemplate"]
