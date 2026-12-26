"""The arguments that several tools take, as JSON schemas."""

from __future__ import annotations

from collections.abc import Mapping
from typing import get_args

from visiofirm.agent.tools.answers import LISTED
from visiofirm.agent.tools.base import JSON
from visiofirm.config import DevicePreference
from visiofirm.domain import UpAxis
from visiofirm.schemas.base import BOX_THRESHOLD

Parameter = Mapping[str, object]

PROJECT = {"type": "string", "description": "Project name (folder), as list_projects returns it."}
IMAGE = {"type": "string", "description": "Image filename within the project."}
CLASS_HOTKEY = {
    "type": ["string", "null"],
    "description": "The key that picks the class in the editors: a letter or 1-9, alone or with Shift "
    "('c', 'shift+3'); null for none. Refused when the editor already uses it.",
}
TASK = {
    "type": "string",
    "description": "Key of one of the project's tasks (list_tasks), to work on it only; "
    "omit for every task when reading, the first task when writing.",
}
VIDEO = {"type": "integer", "description": "Video id, as list_videos returns it."}
FRAME = {"type": "integer", "description": "Frame number, from 0."}
UPLOAD = {"type": "string", "description": "The upload id the user's chat message carries."}
UP_AXIS = {
    "type": "string",
    "enum": list(get_args(UpAxis)),
    "description": "3D scenes: the files' up axis; auto levels each scan on its floor, -y is a camera frame.",
}
LISTED_LIMIT = {
    "type": "integer",
    "minimum": 1,
    "default": LISTED,
    "description": "At most this many in the list, for an image with very many.",
}
DEVICE = {
    "type": "string",
    "enum": list(get_args(DevicePreference)),
    "default": "auto",
    "description": "Where the model runs; 'cpu' when the GPU is out of memory.",
}
# The detector's options, for detect and detect_frame.
DETECTION: dict[str, Parameter] = {
    "prompt": {
        "type": "string",
        "description": "Phrases separated by commas or ' . ', e.g. 'red car, traffic cone'. Overrides classes; "
        "each phrase is labelled with the project class it names ('red car' -> car).",
    },
    "classes": {"type": "array", "items": {"type": "string"}, "description": "Only these project classes."},
    "prompt_map": {
        "type": "object",
        "additionalProperties": {"type": "string"},
        "description": 'Phrase per class, e.g. {"worker": "person wearing a hard hat"}',
    },
    "mode": {
        "type": "string",
        "enum": ["zero-shot", "custom-model", "clip"],
        "default": "zero-shot",
        "description": "custom-model runs the weights or model named by model; clip classifies the image.",
    },
    "box_threshold": {"type": "number", "default": BOX_THRESHOLD},
    "model": {"type": "string", "default": "tiny"},
    "device": DEVICE,
}
# What the click model is told, for segment and segment_frame.
CLICK: dict[str, Parameter] = {
    "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
    "labels": {"type": "array", "items": {"type": "integer"}, "description": "1 include, 0 exclude"},
    "box": {"type": "array", "items": {"type": "number"}},
    "whole_object": {
        "type": "boolean",
        "default": True,
        "description": "false takes the best-scored part instead: a jacket rather than its wearer.",
    },
}
GEOMETRY_PROPERTIES: dict[str, Parameter] = {
    "label": {"type": "string"},
    "task": {"type": "string", "description": "Key of the task it answers, on a project of several."},
    "bbox": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
    "segmentation": {"type": "array", "items": {"type": "number"}},
    "rotation": {"type": "number"},
    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    "mask": {
        "type": "object",
        "description": "Semantic Segmentation: the class's pixels as COCO's uncompressed RLE, "
        "{size: [height, width], counts: [...]}, down the columns, unlabelled run first.",
    },
    "keypoints": {
        "type": "array",
        "description": "Keypoints tasks: [[x, y, v], ...] in the class skeleton's template order; "
        "v is 0 not labelled, 1 occluded, 2 visible.",
        "items": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
    },
    "points": {
        "type": "array",
        "description": "Polyline or point coordinates: [{x, y}, ...] in pixels.",
        "items": {
            "type": "object",
            "properties": {"x": {"type": "number"}, "y": {"type": "number"}},
            "required": ["x", "y"],
        },
    },
    "attributes": {
        "type": "object",
        "description": "Values for the class's attributes (see set_attributes), keyed by attribute key.",
    },
    "track_id": {
        "type": "integer",
        "description": "Video: the persistent track this object belongs to (see list_tracks).",
    },
    "box3d": {
        "type": "object",
        "description": "3D projects: {cx, cy, cz, length, width, height, yaw, pitch, roll} in metres "
        "and radians: in a 3D Bounding Box project the camera frame (+x right, +y down, +z forward), in "
        "a 3D Scene project the scene file's own frame. Get one from lift_box3d or scene_box rather than "
        "estimating it.",
    },
    "text": {"type": "string", "description": "OCR text regions: the transcription."},
    "reading_order": {"type": "integer", "minimum": 1, "description": "OCR: 1..n in reading order."},
    "text_meta": {
        "type": "object",
        "description": "OCR text metadata: language (BCP-47), script (printed|handwritten), "
        "legibility (legible|partly|illegible), granularity (word|line|block).",
    },
}
GEOMETRY = {
    "type": "object",
    "description": "One annotation: label plus bbox [x, y, width, height] in image pixels, "
    "or segmentation [x1, y1, x2, y2, ...] for polygons. Semantic Segmentation projects take mask "
    "(COCO RLE); paint them with segment(save_as_prediction=...) instead of writing RLE.",
    "properties": GEOMETRY_PROPERTIES,
    "required": ["label"],
}
SCOPE: dict[str, Parameter] = {
    "project": PROJECT,
    "images": {"type": "array", "items": {"type": "string"}, "description": "Only these images."},
    "annotation_ids": {"type": "array", "items": {"type": "integer"}},
    "classes": {"type": "array", "items": {"type": "string"}, "description": "Only these classes."},
    "origin": {"type": "string", "description": "Only this origin; * is a wildcard, e.g. model:*."},
    "run_id": {"type": "string", "description": "Only what this model run wrote (see list_runs)."},
    "task": TASK,
}
KIND = {
    "type": "string",
    "enum": ["predictions", "annotations", "all"],
    "default": "all",
    "description": "predictions (suggestions nobody accepted yet), annotations (accepted) or all.",
}


def parameters(required: list[str] | None = None, **props: Parameter) -> JSON:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": False}
