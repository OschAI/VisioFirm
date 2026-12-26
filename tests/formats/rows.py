"""What a project holds, object by object, so that two projects can be compared and read in a diff."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

from visiofirm.core.fields import load_values
from visiofirm.db.repository import ProjectRepository
from visiofirm.domain import Annotation

# What there is to say of an object, by what it is; what it has none of is not in it.
Row = dict[str, object]


def rows(repo: ProjectRepository) -> dict[str, list[Row]]:
    """The objects of each picture or frame, in their order; those of a model beside a person's."""
    found = {}
    for name, item in _items(repo):
        for title, guessed in ((name, False), (f"{name}, proposed", True)):
            if objects := repo.annotations.by_image([item], predictions=guessed).get(item):
                found[title] = [_row(repo, annotation) for annotation in objects]
    return found


def _items(repo: ProjectRepository) -> Iterator[tuple[str, int]]:
    if not repo.setup_type.is_video:
        for image in repo.images.all():
            yield Path(image.path).name, image.image_id
    for video in repo.videos.all():
        for frame in repo.videos.annotated_frames(video.video_id):
            yield f"{video.name}, frame {frame.frame_number}", frame.image_id


def _row(repo: ProjectRepository, annotation: Annotation) -> Row:
    row: Row = {"class": annotation.label, "kind": annotation.kind.value}
    if annotation.box is not None:
        row["box"] = _rounded(annotation.box.xywh)
    if annotation.polygon is not None:
        row["polygon"] = _rounded(annotation.polygon.points)
    if annotation.rotation:
        row["rotation"] = _rounded(annotation.rotation)
    if annotation.mask is not None:
        row["mask"] = list(annotation.mask.counts)
    if annotation.geometry is not None:
        row["geometry"] = _rounded(json.loads(annotation.geometry))
    if values := load_values(annotation.attributes):
        row["attributes"] = values
    if annotation.text is not None:
        row["text"] = annotation.text
        meta = json.loads(annotation.text_meta or "{}")
        row |= {key: value for key, value in meta.items() if value is not None}
    if annotation.reading_order is not None:
        row["reading order"] = annotation.reading_order
    if annotation.confidence is not None:
        row["confidence"] = annotation.confidence
    if annotation.track_id is not None:
        track = repo.tracks.get(annotation.track_id)
        row["track"] = {"class": track.label, "attributes": load_values(track.attributes)}
    return row


def _rounded(value: object) -> object:
    """Six decimals: percentages and turned corners come back a last digit off."""
    if isinstance(value, float | int):
        return round(float(value), 6) + 0.0
    if isinstance(value, dict):
        return {key: _rounded(item) for key, item in value.items()}
    return [_rounded(item) for item in value] if isinstance(value, list | tuple) else value
