"""What versions store: an image's objects as a blob, a commit's manifest, and the names of commits.

Everything here reads what every release stored. 1.6.1 and the beta of 2.0 packed a commit's images alone, and
their objects may name no task, nor have a label map's pixels.
"""

from __future__ import annotations

import hashlib
import json
import zlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal, Self

from pydantic import BaseModel, JsonValue

from visiofirm.core.fields import dump_values, readable_values
from visiofirm.domain import Annotation, AnnotationKind, BBox, Box3D, Mask, Polygon
from visiofirm.errors import ValidationFailed

# One image's objects as they are stored and hashed; :class:`StoredObject` reads one.
Content = list[dict[str, JsonValue]]
RefKind = Literal["branch", "tag"]
UNKNOWN = 0  # the task of objects from before a beta deleted one, which may have been theirs
EMPTY = hashlib.sha256(b"[]").hexdigest()


# --------------------------------------------------------------------------- blobs
class StoredObject(BaseModel):
    """One object of a blob."""

    label: str
    kind: AnnotationKind
    task: int | None = None
    bbox: list[float] | None = None
    rotation: float = 0.0
    polygon: list[float] | None = None
    mask: dict[str, list[int]] | None = None
    box3d: dict[str, float] | None = None
    geometry: str | None = None
    attributes: dict[str, JsonValue] | None = None
    text: str | None = None
    reading_order: int | None = None
    text_meta: JsonValue = None
    track_id: int | None = None

    def annotation(self) -> Annotation:
        if self.task == UNKNOWN:
            raise ValidationFailed(
                "This version has objects whose task is not known: it may be one that was deleted",
                label=self.label,
            )
        if self.kind is AnnotationKind.MASK and not self.mask:
            raise ValidationFailed(
                "This version was committed before VisioFirm 2.0, which did not keep a label map's pixels: "
                "commit the project again",
                label=self.label,
            )
        return Annotation(
            label=self.label,
            kind=self.kind,
            box=BBox.from_sequence(self.bbox) if self.bbox else None,
            polygon=Polygon.from_flat(self.polygon) if self.polygon else None,
            mask=Mask.from_values(self.mask) if self.mask else None,
            box3d=Box3D.from_values(self.box3d) if self.box3d else None,
            rotation=self.rotation,
            task_id=self.task,
            geometry=self.geometry,
            attributes=dump_values(readable_values(self.attributes or {})),
            text=self.text,
            reading_order=self.reading_order,
            text_meta=json.dumps(self.text_meta, sort_keys=True) if self.text_meta else None,
            track_id=self.track_id,
        )


def canonical(annotations: Iterable[Annotation], task_id: int) -> Content:
    """The content of an image's annotations, independent of row ids and authors.

    One that names no task goes under ``task_id``.
    """
    return _in_order(_item(a, a.task_id or task_id) for a in annotations if not a.is_prediction)


def naming_their_task(content: Content, home: int) -> Content:
    """An older commit's objects, each naming its task."""
    return _in_order({"task": home} | item for item in content)


def _in_order(items: Iterable[dict[str, JsonValue]]) -> Content:
    return sorted(items, key=lambda item: json.dumps(item, sort_keys=True))


def _item(a: Annotation, task_id: int) -> dict[str, JsonValue]:
    held: dict[str, JsonValue] = {
        "label": a.label,
        "kind": str(a.kind),
        "task": task_id,
        "bbox": [_rounded(v) for v in a.box.xywh] if a.box is not None else None,
        "rotation": _rounded(a.rotation) if a.rotation else None,
        "polygon": [_rounded(v) for v in a.polygon.points] if a.polygon is not None else None,
        "mask": {key: [*runs] for key, runs in a.mask.as_values().items()} if a.mask is not None else None,
        "box3d": {k: _rounded(v) for k, v in a.box3d.as_values().items()} if a.box3d is not None else None,
        "geometry": a.geometry,
        "attributes": json.loads(a.attributes) if a.attributes else None,
        "text": a.text,
        "reading_order": a.reading_order,
        "text_meta": json.loads(a.text_meta) if a.text_meta is not None else None,
        "track_id": a.track_id,
    }
    return {key: value for key, value in held.items() if value is not None}


def _rounded(value: float) -> float:
    return round(float(value), 3)


def to_annotations(content: Content) -> list[Annotation]:
    return [StoredObject.model_validate(item).annotation() for item in content]


def as_text(content: Content) -> str:
    """A blob as it is stored, and as its hash is taken."""
    return json.dumps(content, sort_keys=True, separators=(",", ":"))


def blob_hash(content: Content) -> str:
    return hashlib.sha256(as_text(content).encode()).hexdigest()


# ------------------------------------------------------------------------- commits
class StoredClass(BaseModel):
    name: str
    attributes: str
    skeleton: str | None
    hotkey: str | None


class StoredTask(BaseModel):
    id: int
    key: str
    name: str
    type: str
    version: int
    config: str
    position: int
    classes: list[StoredClass]


class Manifest(BaseModel):
    """The hash of each image's objects, and the tasks and classes they are of."""

    images: dict[str, str]
    tasks: list[StoredTask] | None  # none in an older commit

    def pack(self) -> bytes:
        stored = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return zlib.compress(stored.encode())

    @classmethod
    def unpack(cls, packed: bytes) -> Self:
        found: dict[str, JsonValue] = json.loads(zlib.decompress(packed))
        if isinstance(found.get("images"), dict):
            return cls.model_validate(found)
        # The images alone. One may be called "images": it has a text, not an object.
        return cls(images={name: str(digest) for name, digest in found.items()}, tasks=None)


@dataclass(frozen=True, slots=True)
class Commit:
    sha: str
    parent: str | None
    merge_parent: str | None
    branch: str
    message: str
    author_id: int | None
    origin: str | None
    created_at: str
    stats: Mapping[str, JsonValue]

    def as_dict(self) -> dict[str, JsonValue]:
        return {
            "sha": self.sha,
            "parent": self.parent,
            "merge_parent": self.merge_parent,
            "branch": self.branch,
            "message": self.message,
            "author_id": self.author_id,
            "origin": self.origin,
            "created_at": self.created_at,
            "stats": dict(self.stats),
        }


@dataclass(frozen=True, slots=True)
class Ref:
    name: str
    kind: RefKind
    commit_sha: str | None
    protected: bool
    created_by: int | None
    created_at: str

    def as_dict(self) -> dict[str, JsonValue]:
        return {
            "name": self.name,
            "kind": self.kind,
            "commit": self.commit_sha,
            "protected": self.protected,
            "created_by": self.created_by,
            "created_at": self.created_at,
        }
