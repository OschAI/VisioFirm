"""Typed answers, and typed annotations to send.

Every answer is the pydantic model the API documents (``visiofirm.schemas``),
so ``image.filename`` autocompletes and ``project.detail().classes`` is a
``list[str]``. A newer server's extra fields are kept, not refused.

VisioFirm 1.6 returned dicts. Through 2.x an answer still reads as one --
``image["filename"]``, ``.get()``, ``.items()``, ``{**answer}`` -- and gives
the plain JSON 1.6 gave, with a ``DeprecationWarning``; that goes in 3.0.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable, Iterator, Mapping, Sequence
from functools import cache
from typing import TYPE_CHECKING, Literal, TypeVar, overload

from pydantic import BaseModel, Field, JsonValue, create_model
from pydantic_core import to_jsonable_python

from visiofirm import schemas

M = TypeVar("M", bound=BaseModel)
D = TypeVar("D")


# The fields of an answer that sign in, or prove who sends.
SECRETS = frozenset({"token", "secret", "api_key"})


class Record(BaseModel):
    """An API answer that 1.6 scripts can still index like the dict it used to be."""

    def __reduce__(self) -> tuple[Callable[[type[BaseModel]], BaseModel], tuple[type[BaseModel]], object]:
        """Pickled by its class, or by the schema where ``record`` made the class, which no module holds."""
        kind = type(self)
        if not SECRETS.isdisjoint(kind.model_fields):
            raise TypeError(
                f"{kind.__name__} holds a secret and cannot be pickled: keep it where secrets are kept"
            )
        schema = kind.__bases__[-1]
        return _blank, (schema if record(schema) is kind else kind,), self.__getstate__()

    def _as_dict(self, use: str) -> dict[str, JsonValue]:
        warnings.warn(
            f"{type(self).__name__}{use} is deprecated: read attributes instead "
            "(dict access is removed in VisioFirm 3.0)",
            DeprecationWarning,
            stacklevel=3,
        )
        found: dict[str, JsonValue] = self.model_dump(mode="json", by_alias=True)
        return found

    def __getitem__(self, key: str) -> JsonValue:
        return self._as_dict(f"[{key!r}]")[key]

    def __contains__(self, key: object) -> bool:
        return key in self._as_dict(".__contains__")

    def get(self, key: str, default: JsonValue = None) -> JsonValue:
        return self._as_dict(".get()").get(key, default)

    def keys(self) -> list[str]:
        return list(self._as_dict(".keys()"))

    def values(self) -> list[JsonValue]:
        return list(self._as_dict(".values()").values())

    def items(self) -> list[tuple[str, JsonValue]]:
        return list(self._as_dict(".items()").items())

    if not TYPE_CHECKING:  # a dict iterates its keys, where a model's type promises pairs

        def __iter__(self) -> Iterator[str]:
            return iter(self._as_dict(" iteration"))

    def __len__(self) -> int:
        return len(self._as_dict(" len()"))

    def __bool__(self) -> bool:
        return True  # an answer is there, as 1.6's dicts always were; without this, `if answer:` would count keys

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Mapping):
            return self._as_dict(" == dict") == dict(other)
        return super().__eq__(other)


@cache
def record(schema: type[BaseModel]) -> type[BaseModel]:
    """``schema`` answering ``obj["key"]`` as well; made once per schema."""
    if issubclass(schema, Record):
        return schema
    bases: tuple[type[BaseModel], ...] = (Record, schema)
    return create_model(schema.__name__, __base__=bases, __module__=schema.__module__)


def tied(answer: Record) -> TypeError:
    """Why an answer that holds a connection is not pickled: it would come back without."""
    return TypeError(
        f"This {type(answer).__name__} is tied to a connection and cannot be pickled: "
        "pickle its model_dump(), or its name or id to read it again"
    )


def _blank(schema: type[BaseModel]) -> BaseModel:
    made = record(schema)
    return made.__new__(made)


def one(schema: type[M], data: JsonValue | bytes) -> M:
    """Validate an answer; fields a newer server added are kept rather than refused."""
    found = record(schema).model_validate(data, extra="allow")
    assert isinstance(found, schema)
    return found


def many(schema: type[M], data: JsonValue | bytes) -> list[M]:
    if not isinstance(data, list):
        raise TypeError(f"Expected a list of {schema.__name__}, got {type(data).__name__}")
    return [one(schema, item) for item in data]


class Frames(dict[int, schemas.FrameAnnotations]):
    """A video's annotated frames by number; ``frames["12"]``, the 1.6 spelling, still works."""

    @staticmethod
    def _number(key: str) -> int | None:
        """The frame a 1.6 key names, if it is one."""
        if not key.isdigit():
            return None
        warnings.warn("frames['12'] is deprecated: use frames[12]", DeprecationWarning, stacklevel=3)
        return int(key)

    def __getitem__(self, number: int | str) -> schemas.FrameAnnotations:
        frame = self._number(number) if isinstance(number, str) else number
        if frame is None:
            raise KeyError(number)
        return super().__getitem__(frame)

    def __contains__(self, number: object) -> bool:
        return super().__contains__(self._number(number) if isinstance(number, str) else number)

    @overload
    def get(self, number: int | str, default: None = None) -> schemas.FrameAnnotations | None: ...
    @overload
    def get(self, number: int | str, default: schemas.FrameAnnotations) -> schemas.FrameAnnotations: ...
    @overload
    def get(self, number: int | str, default: D) -> schemas.FrameAnnotations | D: ...
    def get(self, number: int | str, default: D | None = None) -> schemas.FrameAnnotations | D | None:
        frame = self._number(number) if isinstance(number, str) else number
        return default if frame is None else super().get(frame, default)


class Staged(Record):
    """What :meth:`Client.upload` staged: the ``upload_id`` to import, and what the server refused."""

    upload_id: str
    stored: int
    rejected: list[schemas.RejectedFile]


class Uploaded(Record):
    """Images :meth:`Project.upload` sent: how many were ``added``, ``rejected``, and the ``total`` tried."""

    added: int
    rejected: int
    total: int
    reasons: list[schemas.RejectedFile] = []  # why each was refused


class AgentsState(Record):
    agents_enabled: bool


class DiffSummary(Record):
    images_changed: int
    added: int
    removed: int
    relabeled: int
    moved: int


AnnotationJson = dict[str, JsonValue]


class Relabel(Record):
    from_label: str = Field(alias="from")
    to_label: str = Field(alias="to")
    annotation: AnnotationJson


class Move(Record):
    before: AnnotationJson
    after: AnnotationJson


class ImageDiff(Record):
    image: str
    added: list[AnnotationJson]
    removed: list[AnnotationJson]
    relabeled: list[Relabel]
    moved: list[Move]


class VersionDiff(Record):
    """What changed between two versions: totals, relabels (``"van->car": 3``), and per image the
    annotations added, removed, relabeled and moved."""

    from_ref: str = Field(alias="from")
    to_ref: str = Field(alias="to")
    summary: DiffSummary
    relabels: dict[str, int]
    images: list[ImageDiff]


# ----------------------------------------------------------------- what you send


AttributeValues = Mapping[str, JsonValue]


def _attribute_values(attributes: AttributeValues | None) -> AnnotationJson | None:
    return dict(attributes) if attributes else None


class Box(schemas.AnnotationIn):
    """A box in pixels: ``Box("car", x, y, width, height)``; ``rotation`` (degrees) for oriented boxes.

    In a project of several tasks, ``task`` names the one it answers (the first task otherwise).
    """

    def __init__(
        self,
        label: str,
        x: float,
        y: float,
        width: float,
        height: float,
        /,
        *,
        rotation: float = 0.0,
        confidence: float | None = None,
        task: str | None = None,
        attributes: AttributeValues | None = None,
        track_id: int | None = None,
    ) -> None:
        super().__init__(
            label=label,
            bbox=[x, y, width, height],
            rotation=rotation,
            confidence=confidence,
            task=task,
            attributes=_attribute_values(attributes),
            track_id=track_id,
        )


class Polygon(schemas.AnnotationIn):
    """A polygon through ``points``, ``[(x, y), ...]`` in pixels: ``Polygon("road", [(0, 0), (9, 0), (9, 9)])``."""

    def __init__(
        self,
        label: str,
        points: Sequence[tuple[float, float]],
        /,
        *,
        confidence: float | None = None,
        task: str | None = None,
        attributes: AttributeValues | None = None,
        track_id: int | None = None,
    ) -> None:
        super().__init__(
            label=label,
            segmentation=[float(v) for p in points for v in p],
            confidence=confidence,
            task=task,
            attributes=_attribute_values(attributes),
            track_id=track_id,
        )


class Keypoints(schemas.AnnotationIn):
    """A pose through ``[[x, y, v], ...]`` in the class skeleton's template order: v=0 not
    labelled, 1 occluded, 2 visible (a pair ``(x, y)`` counts as visible)."""

    def __init__(
        self,
        label: str,
        points: Sequence[Sequence[float]],
        /,
        *,
        bbox: Sequence[float] | None = None,
        confidence: float | None = None,
        task: str | None = None,
        attributes: AttributeValues | None = None,
        track_id: int | None = None,
    ) -> None:
        triples = [[float(p[0]), float(p[1]), int(p[2]) if len(p) > 2 else 2] for p in points]
        super().__init__(
            label=label,
            keypoints=triples,
            bbox=list(bbox) if bbox is not None else None,
            confidence=confidence,
            task=task,
            attributes=_attribute_values(attributes),
            track_id=track_id,
        )


class Polyline(schemas.AnnotationIn):
    """An open line through ``[(x, y), ...]`` in pixels."""

    def __init__(
        self,
        label: str,
        points: Sequence[tuple[float, float]],
        /,
        *,
        confidence: float | None = None,
        task: str | None = None,
        attributes: AttributeValues | None = None,
        track_id: int | None = None,
    ) -> None:
        super().__init__(
            label=label,
            geometry={"points": [[float(x), float(y)] for x, y in points]},
            confidence=confidence,
            task=task,
            attributes=_attribute_values(attributes),
            track_id=track_id,
        )


class Point(schemas.AnnotationIn):
    """One point at ``(x, y)`` pixels."""

    def __init__(
        self,
        label: str,
        x: float,
        y: float,
        /,
        *,
        confidence: float | None = None,
        task: str | None = None,
        attributes: AttributeValues | None = None,
        track_id: int | None = None,
    ) -> None:
        super().__init__(
            label=label,
            geometry={"x": float(x), "y": float(y)},
            confidence=confidence,
            task=task,
            attributes=_attribute_values(attributes),
            track_id=track_id,
        )


class TextRegion(schemas.AnnotationIn):
    """An OCR text region: a box (or polygon) with its transcription.

    ``TextRegion("60606", x=10, y=20, width=90, height=24, reading_order=1)``,
    or pass ``points=[(x, y), ...]`` for a polygon; its classes are optional
    entity types (``label="phone number"``).
    """

    def __init__(
        self,
        text: str,
        *,
        label: str = "text",
        x: float | None = None,
        y: float | None = None,
        width: float | None = None,
        height: float | None = None,
        bbox: Sequence[float] | None = None,
        points: Sequence[tuple[float, float]] | None = None,
        rotation: float = 0.0,
        reading_order: int | None = None,
        language: str | None = None,
        script: Literal["printed", "handwritten"] | None = None,
        legibility: Literal["legible", "partly", "illegible"] | None = None,
        granularity: Literal["word", "line", "block"] | None = None,
        confidence: float | None = None,
        task: str | None = None,
    ) -> None:
        if bbox is None and x is not None and y is not None and width is not None and height is not None:
            bbox = [x, y, width, height]
        meta_values: dict[str, object] = {}
        for key, value in (
            ("language", language),
            ("script", script),
            ("legibility", legibility),
            ("granularity", granularity),
        ):
            if value is not None:
                meta_values[key] = value
        meta = schemas.TextMeta.model_validate(meta_values) if meta_values else None
        super().__init__(
            label=label,
            bbox=list(bbox) if bbox is not None else None,
            segmentation=[float(v) for pair in points for v in pair] if points else None,
            rotation=rotation,
            text=text,
            reading_order=reading_order,
            text_meta=meta,
            confidence=confidence,
            task=task,
        )


# A 1.6 dict (``{"label": "car", "bbox": [...]}``) is still accepted everywhere.
AnnotationInput = schemas.AnnotationIn | Mapping[str, JsonValue]


def annotation_json(item: AnnotationInput) -> JsonValue:
    if isinstance(item, schemas.AnnotationIn):
        found: JsonValue = item.model_dump(mode="json", exclude_none=True)
        return found
    as_json: JsonValue = to_jsonable_python(item)  # a 1.6 dict, which may hold answers (models) as values
    return as_json
