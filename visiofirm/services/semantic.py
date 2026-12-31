"""Label maps for Semantic Segmentation projects.

An image's label map gives every pixel one class or none. It is stored as one
:class:`~visiofirm.domain.Mask` annotation per class -- COCO's run-length
encoding, in the table every other annotation lives in -- so review,
acceptance, provenance, versions and the agent's undo treat a class's pixels
like any other annotation. This module turns one form into the other.

Masks of an image never overlap once saved (:func:`disjoint`). Where they
still could -- a bulk accept turns predictions into annotations without
looking at the pixels -- :func:`compose` settles it: the earlier annotation
keeps the pixel, and predictions fill only what no annotation covers, the
surest first.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from functools import cache

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image

from visiofirm.core.pictures import UNREADABLE
from visiofirm.domain import Annotation, AnnotationKind, BBox, Mask
from visiofirm.errors import ValidationFailed

# Index 255 of a label PNG is "void" in Pascal VOC and most of its successors.
VOID = 255
MAX_CLASSES = 254
_Index = np.uint8 | np.uint16 | np.int32 | np.int64


def encode(pixels: NDArray[np.bool_]) -> Mask:
    """A boolean ``(H, W)`` array as COCO's uncompressed RLE, column-major."""
    height, width = pixels.shape
    flat = np.ascontiguousarray(pixels.T).reshape(-1).astype(np.int8)
    edges = np.flatnonzero(np.diff(flat)) + 1
    runs = np.diff(np.concatenate(([0], edges, [flat.size])))
    if flat.size and flat[0]:
        runs = np.concatenate(([0], runs))
    return Mask(height, width, tuple(int(run) for run in runs))


def decode(mask: Mask) -> NDArray[np.bool_]:
    """The boolean ``(H, W)`` array a mask covers."""
    values = np.arange(len(mask.counts)) % 2 == 1
    return np.repeat(values, mask.counts).reshape(mask.width, mask.height).T


def turned(mask: Mask, turn: Image.Transpose) -> Mask:
    """The mask of a picture that is turned so."""
    pixels = Image.fromarray(decode(mask).astype(np.uint8)).transpose(turn)
    return encode(np.asarray(pixels) > 0)


def _annotation(pixels: NDArray[np.bool_], label: str, confidence: float | None) -> Annotation | None:
    if not pixels.any():
        return None
    x, y, width, height = cv2.boundingRect(pixels.astype(np.uint8))
    return Annotation(
        label=label,
        kind=AnnotationKind.MASK,
        box=BBox(float(x), float(y), float(width), float(height)),
        mask=encode(pixels),
        confidence=confidence,
    )


def _require_size(item: Annotation, height: int, width: int) -> None:
    if item.mask is not None and (item.mask.height, item.mask.width) != (height, width):
        raise ValidationFailed(
            "A mask must be the size of its image",
            label=item.label,
            mask=[item.mask.width, item.mask.height],
            image=[width, height],
        )


def compose(
    annotations: Sequence[Annotation], height: int, width: int
) -> tuple[NDArray[np.uint16], list[str]]:
    """The label map these masks make, and its classes: index ``i + 1`` is ``labels[i]``.

    Annotations first, each keeping the pixels it reaches first; then
    predictions, surest first, only where no annotation is.
    """
    labels: list[str] = []
    indices: dict[str, int] = {}
    painted = np.zeros((height, width), dtype=np.uint16)
    people = [a for a in annotations if not a.is_prediction]
    models = sorted((a for a in annotations if a.is_prediction), key=lambda a: -(a.confidence or 0.0))
    for item in (*people, *models):
        if item.mask is None:
            continue
        _require_size(item, height, width)
        if item.label not in indices:
            labels.append(item.label)
            indices[item.label] = len(labels)
        free = decode(item.mask) & (painted == 0)
        painted[free] = indices[item.label]
    return painted, labels


def split(
    label_map: NDArray[_Index],
    labels: Sequence[str],
    confidences: Mapping[str, float] | None = None,
) -> list[Annotation]:
    """One mask per class present in ``label_map``; index ``i + 1`` is ``labels[i]``.

    With ``confidences`` the masks are predictions, each with its class's.
    """
    found = []
    for index in np.unique(label_map).tolist():
        if not 0 < index <= len(labels):
            continue
        label = labels[index - 1]
        confidence = confidences.get(label, 0.0) if confidences is not None else None
        made = _annotation(label_map == index, label, confidence)
        if made is not None:
            found.append(made)
    return found


def disjoint(annotations: Sequence[Annotation], height: int, width: int) -> list[Annotation]:
    """The annotations with no pixel in two masks, one mask per class.

    Predictions pass through as they are: they are proposals, and
    :func:`compose` already shows them under whatever annotation covers them.
    """
    people = [a for a in annotations if not a.is_prediction]
    proposals = [a for a in annotations if a.is_prediction]
    for item in proposals:
        _require_size(item, height, width)
    extras: dict[str, tuple[str | None, int | None]] = {}
    for item in people:
        if item.label not in extras or (extras[item.label][0] is None and item.attributes):
            extras[item.label] = (item.attributes, item.task_id)
    label_map, labels = compose(people, height, width)
    merged = []
    for made in split(label_map, labels):
        attributes, task_id = extras.get(made.label, (None, None))
        merged.append(
            replace(
                made,
                attributes=attributes,
                task_id=task_id if task_id is not None else made.task_id,
            )
        )
    return [*merged, *proposals]


def coverage(annotations: Sequence[Annotation]) -> dict[str, int]:
    """Labelled pixels per class, annotations only."""
    pixels: dict[str, int] = {}
    for item in annotations:
        if item.mask is not None and not item.is_prediction:
            pixels[item.label] = pixels.get(item.label, 0) + item.mask.area
    return pixels


# ------------------------------------------------------------ model output
def from_instances(
    masks: Sequence[NDArray[np.bool_]], labels: Sequence[str], scores: Sequence[float]
) -> list[Annotation]:
    """Predictions from instance masks (an open-vocabulary detector's): where
    two overlap the surer one wins, and a class is as sure as its surest object."""
    if not masks:
        return []
    height, width = masks[0].shape
    painted = np.zeros((height, width), dtype=np.uint16)
    classes = list(dict.fromkeys(labels))
    confidences: dict[str, float] = {}
    for index in np.argsort(scores).tolist():
        label = labels[index]
        painted[masks[index] > 0] = classes.index(label) + 1
        confidences[label] = max(confidences.get(label, 0.0), float(scores[index]))
    return split(painted, classes, confidences)


def from_class_map(
    class_map: NDArray[_Index],
    names: Mapping[int, str],
    scores: Mapping[int, float],
    project_label: Callable[[str], str | None],
) -> list[Annotation]:
    """Predictions from a semantic model's class map, for the classes the
    project has (``project_label`` names a model class in the project's terms)."""
    present = np.unique(class_map)
    lookup = np.zeros(int(present[-1]) + 1, dtype=np.uint16)
    labels: list[str] = []
    confidences: dict[str, float] = {}
    for model_class in present:
        label = project_label(names.get(int(model_class), ""))
        if label is None:
            continue
        if label not in labels:
            labels.append(label)
        lookup[model_class] = labels.index(label) + 1
        confidences[label] = max(confidences.get(label, 0.0), scores.get(int(model_class), 1.0))
    return split(lookup[class_map], labels, confidences)


# -------------------------------------------------------------- label PNGs
@cache
def palette() -> list[int]:
    """Pascal VOC's colour map, flat RGB for 256 indices: the colours label PNGs are read in."""
    flat: list[int] = []
    for index in range(256):
        red = green = blue = 0
        code = index
        for bit in range(8):
            red |= ((code >> 0) & 1) << (7 - bit)
            green |= ((code >> 1) & 1) << (7 - bit)
            blue |= ((code >> 2) & 1) << (7 - bit)
            code >>= 3
        flat += [red, green, blue]
    return flat


def to_png(annotations: Sequence[Annotation], classes: Sequence[str], height: int, width: int) -> bytes:
    """An indexed PNG of the image's label map: index ``i + 1`` is ``classes[i]``, 0 unlabelled."""
    if len(classes) > MAX_CLASSES:
        raise ValidationFailed("A label PNG holds at most 254 classes", classes=len(classes))
    composed, labels = compose(annotations, height, width)
    indices = np.zeros(len(labels) + 1, dtype=np.uint8)
    for index, label in enumerate(labels, start=1):
        if label in classes:
            indices[index] = classes.index(label) + 1
    picture = Image.fromarray(indices[composed], mode="P")
    picture.putpalette(palette())
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    return buffer.getvalue()


def read_label_png(data: bytes, height: int, width: int) -> NDArray[np.uint8]:
    """A label PNG's ``(height, width)`` class indices, refused unless it is one such channel.

    Its size is checked from its header, before a pixel is decoded: a few
    bytes of PNG can claim a picture of hundreds of megabytes.
    """
    try:
        with Image.open(io.BytesIO(data)) as picture:
            if picture.size != (width, height):
                raise ValidationFailed(
                    "The label PNG must be the size of its image",
                    png=list(picture.size),
                    image=[width, height],
                )
            if picture.mode not in ("P", "L"):
                raise ValidationFailed("A label PNG has one channel of class indices", mode=picture.mode)
            return np.asarray(picture)
    except UNREADABLE as exc:
        raise ValidationFailed("Not a readable PNG", cause=str(exc)) from exc


def from_png(data: bytes, classes: Sequence[str], height: int, width: int) -> list[Annotation]:
    """The masks of a label PNG: one channel, index ``i + 1`` for ``classes[i]``.

    0 and 255 (void) are unlabelled; any other index past the classes is refused.
    """
    label_map = read_label_png(data, height, width)
    label_map = np.where(label_map == VOID, 0, label_map)
    unknown = sorted({int(v) for v in np.unique(label_map)} - set(range(len(classes) + 1)))
    if unknown:
        raise ValidationFailed("Class indices past the project's classes", indices=unknown[:20])
    return split(label_map, classes)
