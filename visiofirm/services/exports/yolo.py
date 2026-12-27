"""YOLO: a label file per image, and a ``data.yaml`` with the classes and the splits."""

from __future__ import annotations

from collections.abc import Sequence
from zipfile import ZipFile

import yaml

from visiofirm.annotypes.coordinates import points_of
from visiofirm.domain import Annotation, ImageRecord
from visiofirm.services.exports.contents import Contents, about, outline
from visiofirm.services.exports.pictures import with_pictures


def write_images(contents: Contents, archive: ZipFile) -> None:
    names = list(contents.schemas)
    numbers = {name: number for number, name in enumerate(names)}
    for split, records in contents.splits.items():
        for record in with_pictures(archive, f"{split}/images", records, contents.own_name):
            if record.path in contents.unannotated:
                continue  # an empty file would say that there is nothing to see on it
            rows = [
                " ".join(map(str, (numbers[annotation.label], *cells)))
                for annotation in contents.of(record)
                if (cells := _cells(annotation, contents.shape, record))
            ]
            archive.writestr(f"{split}/labels/{contents.own_stem(record)}.txt", "\n".join(rows))

    # A split that lost all its pictures has no folder in the archive, and a trainer would stop there.
    kept = {member.split("/")[0] for member in archive.namelist()}
    kept |= {name for name, records in contents.splits.items() if not records}
    folders = {name: f"{name}/images" if name in kept else "" for name in ("train", "val", "test")}
    # A trainer does not start without images to validate on.
    folders["val"] = folders["val"] or folders["train"]
    manifest: dict[str, object] = {
        "names": names,
        "nc": len(names),
        **folders,
        "VisioFirm": about(contents.repo),
    }
    if contents.shape == "keypoints":
        manifest |= _pose(contents)
    archive.writestr("data.yaml", yaml.dump(manifest, default_flow_style=False))


def _cells(annotation: Annotation, shape: str, record: ImageRecord) -> Sequence[float]:
    """An object's row but for its class, as fractions of the picture; empty when it has no such shape."""
    box, width, height = annotation.box, record.width, record.height
    if shape in ("box", "keypoints") and box is not None:
        centred = (
            (box.x + box.width / 2) / width,
            (box.y + box.height / 2) / height,
            box.width / width,
            box.height / height,
        )
        joints = points_of(annotation) if shape == "keypoints" else ()
        return [*centred, *(cell for x, y, v in joints for cell in (x / width, y / height, v))]
    if shape == "keypoints":
        return ()
    corners = outline(annotation, shape)
    return [value / (height if index % 2 else width) for index, value in enumerate(corners)]


def _pose(contents: Contents) -> dict[str, object]:
    """``kpt_shape`` and ``flip_idx`` for YOLO-pose, from the class skeletons."""
    skeletons = [schema.skeleton for schema in contents.schemas.values() if schema.skeleton is not None]
    count = max((len(skeleton.points) for skeleton in skeletons), default=0) or max(
        (len(points_of(a)) for held in contents.annotations.values() for a in held), default=0
    )
    if not count:
        return {}
    pairs = next((skeleton.flip for skeleton in skeletons if skeleton.flip), ())
    if not pairs:
        return {"kpt_shape": [count, 3]}
    flipped = list(range(count))
    for left, right in pairs:
        if left < count and right < count:
            flipped[left], flipped[right] = right, left
    return {"kpt_shape": [count, 3], "flip_idx": flipped}
