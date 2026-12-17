"""Skeleton templates for keypoint tasks.

A skeleton names a class's joints in the order a keypoint annotation stores
them, the edges that connect them, and optional left/right pairs to mirror a
pose. Each point may carry a colour; the editor otherwise draws the template
in its class's colour. COCO's 17-joint person is built in, and a class may
carry its own template as JSON.
"""

from __future__ import annotations

import json
from typing import Self

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from visiofirm.errors import ValidationFailed, validation_detail

COCO17_NAMES = (
    "nose",
    "left_eye",
    "right_eye",
    "left_ear",
    "right_ear",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
)
COCO17_EDGES = (
    (15, 13),
    (13, 11),
    (16, 14),
    (14, 12),
    (11, 12),
    (5, 11),
    (6, 12),
    (5, 6),
    (5, 7),
    (6, 8),
    (7, 9),
    (8, 10),
    (1, 2),
    (0, 1),
    (0, 2),
    (1, 3),
    (2, 4),
    (3, 5),
    (4, 6),
)
# Left/right pairs, 0-based indices into ``COCO17_NAMES``.
COCO17_FLIP = (
    (1, 2),
    (3, 4),
    (5, 6),
    (7, 8),
    (9, 10),
    (11, 12),
    (13, 14),
    (15, 16),
)

MAX_POINTS = 200


class SkeletonPoint(BaseModel):
    """One joint of a skeleton, in template order."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    color: str | None = Field(
        default=None, pattern=r"^#[0-9a-fA-F]{6}$", description="Optional point colour as #rrggbb."
    )

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A point needs a name")
        return cleaned


class Skeleton(BaseModel):
    """A named set of joints, the edges between them and optional flip pairs."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="Skeleton", min_length=1, max_length=120)
    points: list[SkeletonPoint] = Field(min_length=1, max_length=MAX_POINTS)
    edges: list[tuple[int, int]] = Field(default_factory=list)
    colors: list[str] = Field(
        default_factory=list, description="Optional colour per point (#rrggbb), in template order."
    )
    flip: list[tuple[int, int]] = Field(
        default_factory=list,
        validation_alias=AliasChoices("flip", "flip_pairs", "pairs"),
        description="Left/right point pairs; mirroring swaps these two.",
    )

    @field_validator("points", mode="before")
    @classmethod
    def _names_as_points(cls, value: object) -> object:
        """Accept plain point names as a short form: ``["nose", "left_eye"]``."""
        if isinstance(value, list):
            return [{"name": item} if isinstance(item, str) else item for item in value]
        return value

    @model_validator(mode="after")
    def _check(self) -> Self:
        names = [point.name for point in self.points]
        if len(set(names)) != len(names):
            raise ValueError("Skeleton point names must be unique")
        count = len(self.points)
        if self.colors and len(self.colors) != count:
            raise ValueError("Skeleton colors must give one colour per point")
        for colour in self.colors:
            if (
                len(colour) != 7
                or not colour.startswith("#")
                or any(c not in "0123456789abcdefABCDEF" for c in colour[1:])
            ):
                raise ValueError(f"Colour {colour!r} is not #rrggbb")
        for edge in self.edges:
            if not (0 <= edge[0] < count and 0 <= edge[1] < count) or edge[0] == edge[1]:
                raise ValueError(f"Skeleton edge {list(edge)} does not join two different points")
        seen: set[int] = set()
        for left, right in self.flip:
            if not (0 <= left < count and 0 <= right < count) or left == right:
                raise ValueError(f"Flip pair {[left, right]} does not name two different points")
            if left in seen or right in seen:
                raise ValueError("Each point may appear in at most one flip pair")
            seen.update((left, right))
        return self


COCO17 = Skeleton(
    name="COCO person",
    points=[SkeletonPoint(name=name) for name in COCO17_NAMES],
    edges=list(COCO17_EDGES),
    flip=list(COCO17_FLIP),
)

PRESETS: dict[str, Skeleton] = {"coco17": COCO17}

SkeletonInput = Skeleton | str | None


def parse_skeleton(value: object) -> Skeleton | None:
    """A skeleton template: a preset's key, a ``Skeleton`` mapping, or ``None``."""
    if value is None:
        return None
    if isinstance(value, str):
        preset = PRESETS.get(value.strip().lower())
        if preset is None:
            raise ValidationFailed("Unknown skeleton preset", skeleton=value, presets=sorted(PRESETS))
        return preset.model_copy(deep=True)
    try:
        if isinstance(value, Skeleton):
            return value.model_validate(value.model_dump())
        if isinstance(value, BaseModel):
            return Skeleton.model_validate(value.model_dump())
        if isinstance(value, (dict, list)):
            return Skeleton.model_validate(value)
    except ValueError as exc:  # pydantic ValidationError is a ValueError
        raise ValidationFailed("Invalid skeleton template", errors=validation_detail(exc)) from None
    raise ValidationFailed("A skeleton is a preset name or a JSON object")


def load_skeleton(text: str | None) -> Skeleton | None:
    """Read a stored skeleton column; ``None`` or blank is no template."""
    if not text:
        return None
    try:
        return Skeleton.model_validate(json.loads(text))
    except ValueError as exc:
        raise ValidationFailed("Stored skeleton template is invalid", errors=validation_detail(exc)) from None


def dump_skeleton(skeleton: Skeleton | None) -> str | None:
    if skeleton is None:
        return None
    return json.dumps(skeleton.model_dump(mode="json", exclude_none=True), separators=(",", ":"))


def flip_map(skeleton: Skeleton) -> dict[int, int]:
    """Point index to its mirror, both directions; unpaired points map to themselves."""
    pairs = {index: index for index in range(len(skeleton.points))}
    for left, right in skeleton.flip:
        pairs[left] = right
        pairs[right] = left
    return pairs
